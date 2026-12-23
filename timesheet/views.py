from django.db import models
from django.shortcuts import render, redirect, get_object_or_404
from django.views.generic import ListView, CreateView, UpdateView, DeleteView, TemplateView, View
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_POST
from django.contrib import messages
from django.urls import reverse_lazy, reverse
from django.db.models import Sum, Count, Q
from django.utils import timezone
from django.http import HttpResponse, JsonResponse, HttpResponseForbidden
import csv
import io
import json
import re
from decimal import Decimal
from datetime import datetime, date, timedelta
from django.views.generic import DetailView

from .models import *
from .forms import *


# Template Mixins
class AjaxTemplateMixin:
    def get_template_names(self):
        if self.request.headers.get('x-requested-with') == 'XMLHttpRequest' or self.request.GET.get('modal'):
            return ['timesheet/modal_form.html']
        return [self.template_name]

# Permission Mixins
class AdminRequiredMixin(UserPassesTestMixin):
    def test_func(self):
        user = self.request.user
        if not user.is_authenticated:
            return False
        if user.is_superuser:
            return True
        return hasattr(user, 'employee') and user.employee.role == 'ADMIN'

class ManagerRequiredMixin(UserPassesTestMixin):
    def test_func(self):
        user = self.request.user
        if not user.is_authenticated:
            return False
        if user.is_superuser:
            return True
        return hasattr(user, 'employee') and user.employee.role in ['ADMIN', 'MANAGER']

# Auth Views
class RegisterView(CreateView):
    form_class = RegistrationForm
    template_name = 'registration/register.html'
    success_url = reverse_lazy('login')

    def form_valid(self, form):
        response = super().form_valid(form)
        raw_password = form.cleaned_data.get('password1') or form.cleaned_data.get('password')
        if raw_password and hasattr(self.object, 'employee'):
            self.object.employee.set_raw_password(raw_password)
            self.object.employee.save()
        return response

# Dashboard
class DashboardView(LoginRequiredMixin, TemplateView):
    template_name = 'timesheet/dashboard.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        today = timezone.now().date()
        first_day_of_month = today.replace(day=1)

        employee = getattr(self.request.user, 'employee', None)
        is_manager_or_admin = self.request.user.is_superuser or (employee and employee.role in ['ADMIN', 'MANAGER'])
        context['is_manager_or_admin'] = is_manager_or_admin
        context['today'] = today

        # ---------------------------------------------
        # Employee Personal Work Overview (Daily & Monthly)
        # ---------------------------------------------
        if employee:
            user_today_entries = TimesheetEntry.objects.filter(
                employee=employee,
                date=today
            ).select_related('project', 'task')
            context['today_entries'] = user_today_entries
            today_sum = user_today_entries.aggregate(Sum('hours'))['hours__sum'] or 0
            context['today_hours'] = today_sum
            context['today_target_percent'] = min(100, int((float(today_sum) / 8.0) * 100))

            # Today's hours by project
            today_by_proj = {}
            for e in user_today_entries:
                p_name = e.project.name
                today_by_proj[p_name] = today_by_proj.get(p_name, 0) + float(e.hours)
            context['today_by_project'] = [{'project': k, 'hours': round(v, 2)} for k, v in today_by_proj.items()]

            # Month's hours & distribution
            month_user_entries = TimesheetEntry.objects.filter(
                employee=employee,
                date__gte=first_day_of_month,
                date__lte=today
            ).select_related('project')
            month_user_total = month_user_entries.aggregate(Sum('hours'))['hours__sum'] or 0
            context['total_hours_month'] = month_user_total

            month_by_proj = {}
            for e in month_user_entries:
                p_name = e.project.name
                month_by_proj[p_name] = month_by_proj.get(p_name, 0) + float(e.hours)
            context['month_by_project'] = [
                {
                    'project': k,
                    'hours': round(v, 2),
                    'percent': int((v / float(month_user_total) * 100)) if month_user_total > 0 else 0
                }
                for k, v in month_by_proj.items()
            ]

            context['total_active_projects_count'] = ProjectAllocation.objects.filter(
                employee=employee,
                start_date__lte=today,
                end_date__gte=today,
                project__is_archived=False
            ).values('project_id').distinct().count()

            context['recent_entries'] = TimesheetEntry.objects.filter(
                employee=employee
            ).select_related('project', 'task').order_by('-date', '-id')[:6]

            context['allocations'] = ProjectAllocation.objects.filter(
                employee=employee,
                start_date__lte=today,
                end_date__gte=today,
                project__is_archived=False
            ).select_related('project')

        # ---------------------------------------------
        # Admin / Manager Team Analytics
        # ---------------------------------------------
        if is_manager_or_admin:
            all_today_entries = TimesheetEntry.objects.filter(
                date=today
            ).select_related('employee__user', 'project', 'task')
            admin_today_hours = all_today_entries.aggregate(Sum('hours'))['hours__sum'] or 0
            context['admin_today_hours'] = admin_today_hours
            context['admin_today_entries'] = all_today_entries

            context['total_employees_allocated'] = Employee.objects.filter(
                allocations__start_date__lte=today,
                allocations__end_date__gte=today,
                allocations__project__is_archived=False
            ).distinct().count()

            context['total_hours_month'] = TimesheetEntry.objects.filter(
                date__gte=first_day_of_month,
                date__lte=today
            ).aggregate(Sum('hours'))['hours__sum'] or 0

            context['total_employees'] = Employee.objects.count()
            context['total_active_projects_count'] = Project.objects.filter(is_archived=False).exclude(status='COMPLETED').count()

            context['recent_entries'] = TimesheetEntry.objects.select_related(
                'employee__user', 'project', 'task'
            ).order_by('-date', '-id')[:6]

            context['allocations'] = ProjectAllocation.objects.filter(
                start_date__lte=today,
                end_date__gte=today,
                project__is_archived=False
            ).select_related('employee__user', 'project')

            # SG-03: Per-employee progress cards for Admin / Manager
            week_start = today - timedelta(days=today.weekday())
            week_end = week_start + timedelta(days=6)
            approved_employees = Employee.objects.filter(
                is_active=True, status='APPROVED'
            ).select_related('user').order_by('user__first_name', 'user__username')
            employee_progress_cards = []
            for emp_obj in approved_employees:
                emp_tasks = Task.objects.filter(assigned_to=emp_obj)
                completed_qs = emp_tasks.filter(status='COMPLETED')
                tasks_done = completed_qs.count()
                done_on_time = 0
                for t in completed_qs.only('due_date', 'completed_at'):
                    if not t.due_date:
                        done_on_time += 1
                    elif t.completed_at and t.completed_at.date() <= t.due_date:
                        done_on_time += 1
                overdue_count = emp_tasks.filter(
                    due_date__lt=today
                ).exclude(status='COMPLETED').count()
                hours_week = TimesheetEntry.objects.filter(
                    employee=emp_obj,
                    date__gte=week_start,
                    date__lte=week_end
                ).aggregate(total=Sum('hours'))['total'] or 0
                employee_progress_cards.append({
                    'employee': emp_obj,
                    'tasks_done': tasks_done,
                    'done_on_time': done_on_time,
                    'overdue': overdue_count,
                    'hours_week': hours_week,
                })
            context['employee_progress_cards'] = employee_progress_cards
            context['week_start'] = week_start
            context['week_end'] = week_end

        # ---------------------------------------------
        # Active Projects Overview (Remaining time & Lifecycle pipeline)
        # ---------------------------------------------
        if is_manager_or_admin:
            active_projects = Project.objects.filter(is_archived=False).order_by('-start_date')[:6]
        elif employee:
            active_projects = Project.objects.filter(
                allocations__employee=employee,
                is_archived=False
            ).distinct().order_by('-start_date')[:6]
        else:
            active_projects = Project.objects.none()

        context['active_projects_list'] = active_projects
        return context

# Project Views
# class ProjectListView(LoginRequiredMixin, ListView):
#     model = Project
#     template_name = 'timesheet/project_list.html'
#     context_object_name = 'projects'
#     paginate_by = 10
from django.db.models import Q

from django.views.generic import ListView
from django.contrib.auth.mixins import LoginRequiredMixin
from .models import Project

from django.views.generic import ListView
from django.contrib.auth.mixins import LoginRequiredMixin
from django.utils import timezone
from .models import Project

from django.utils import timezone
from django.db.models import Prefetch, Q

class ProjectListView(LoginRequiredMixin, ListView):
    model = Project
    template_name = 'timesheet/project_list.html'
    context_object_name = 'projects'
    paginate_by = 10

    def get_queryset(self):
        user = self.request.user
        user_employee = getattr(user, 'employee', None)
        today = timezone.now().date()
        show_archived = self.request.GET.get('archived')

        queryset = Project.objects.all()

        # Admin / Manager / Superuser → all projects
        if user.is_superuser or (user_employee and user_employee.role in ['ADMIN', 'MANAGER']):
            if show_archived:
                queryset = queryset.filter(is_archived=True)
            else:
                queryset = queryset.filter(is_archived=False)

        # Employee → only allocated projects in current date range (or all active if requested via ?all=1)
        elif user_employee and user_employee.role == 'EMPLOYEE':
            show_all = self.request.GET.get('all') == '1'
            if show_all:
                queryset = queryset.filter(is_archived=False)
            else:
                queryset = queryset.filter(
                    allocations__employee=user_employee
                ).filter(
                    Q(allocations__end_date__gte=today) | Q(allocations__end_date__isnull=True)
                ).filter(
                    is_archived=False
                ).distinct()
        else:
            queryset = Project.objects.none()

        # Annotate milestone count
        queryset = queryset.annotate(
            milestone_count=Count('milestones')
        )
        # Prefetch active allocations
        active_allocations = ProjectAllocation.objects.filter(
            Q(end_date__gte=today) | Q(end_date__isnull=True)
        ).select_related('employee__user')

        queryset = queryset.prefetch_related(
            Prefetch('allocations', queryset=active_allocations, to_attr='active_allocs')
        )

        return queryset.order_by('-id')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        user_employee = getattr(user, 'employee', None)
        context['show_all'] = self.request.GET.get('all') == '1'

        # Attach tab view permissions to each project for current user
        for p in context.get('projects', []):
            p.tab_perms = p.get_user_tab_permissions(user)

        if user_employee:
            today = timezone.now().date()
            context['user_allocated_project_ids'] = list(
                ProjectAllocation.objects.filter(
                    employee=user_employee
                ).filter(
                    Q(end_date__gte=today) | Q(end_date__isnull=True)
                ).values_list('project_id', flat=True)
            )
            context['user_pending_request_project_ids'] = list(
                ProjectAllocationRequest.objects.filter(
                    employee=user_employee,
                    status='PENDING'
                ).values_list('project_id', flat=True)
            )
        return context

# Archive Project View
class ProjectArchiveView(ManagerRequiredMixin, View):
    def post(self, request, pk):
        project = get_object_or_404(Project, pk=pk)

        project.is_archived = not project.is_archived
        project.save()

        return redirect(request.META.get('HTTP_REFERER', 'project_list'))
class ProjectCreateView(ManagerRequiredMixin, AjaxTemplateMixin, CreateView):
    model = Project
    form_class = ProjectForm
    template_name = 'timesheet/form_page.html'
    success_url = reverse_lazy('project_list')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        if self.request.POST:
            context["milestone_formset"] = MilestoneFormSet(self.request.POST,prefix="milestones")
            context["document_formset"] = DocumentFormSet(self.request.POST, self.request.FILES,prefix="documents")

        else:
            context["milestone_formset"] = MilestoneFormSet(prefix="milestones")
            context["document_formset"] = DocumentFormSet(prefix="documents"    )

        return context

    def form_valid(self, form):
        context = self.get_context_data()
        milestone_formset = context["milestone_formset"]
        document_formset = context["document_formset"]
        print("ccc",context)

        # 🔥 SAVE PROJECT FIRST
        self.object = form.save()

        # 🔥 ATTACH INSTANCE BEFORE VALIDATION
        milestone_formset.instance = self.object
        document_formset.instance = self.object

        if milestone_formset.is_valid() and document_formset.is_valid():
            milestone_formset.save()
            document_formset.save()
            return redirect(self.success_url)

        return self.form_invalid(form)
class ProjectUpdateView(ManagerRequiredMixin, AjaxTemplateMixin, UpdateView):
    model = Project
    form_class = ProjectForm
    template_name = 'timesheet/form_page.html'
    success_url = reverse_lazy('project_list')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        if self.request.POST:
            context["milestone_formset"] = MilestoneFormSet(self.request.POST, instance=self.object,prefix="milestones")
            context["document_formset"] = DocumentFormSet(self.request.POST, self.request.FILES, instance=self.object,prefix="documents")

        else:
            context["milestone_formset"] = MilestoneFormSet(instance=self.object,prefix="milestones")
            context["document_formset"] = DocumentFormSet(instance=self.object,prefix="documents")

        return context

    def form_valid(self, form):
        context = self.get_context_data()
        milestone_formset = context["milestone_formset"]
        document_formset = context["document_formset"]
        print("ccc",context)
        # 🔥 DON'T SAVE YET
        self.object = form.save(commit=False)

        # attach instance BEFORE validation
        milestone_formset.instance = self.object
        document_formset.instance = self.object

        if milestone_formset.is_valid() and document_formset.is_valid():
            self.object.save()  # ✅ save project AFTER validation
            milestone_formset.save()
            document_formset.save()
            return redirect(self.success_url)

        return self.form_invalid(form)
@login_required
def allocate_employee(request, project_id):
    project = get_object_or_404(Project, pk=project_id)

    if request.method == "POST":
        employee_id = request.POST.get("employee")
        employee = Employee.objects.get(id=employee_id)
        start_date = request.POST.get("start_date")
        end_date = request.POST.get("end_date")

        ProjectAllocation.objects.get_or_create(
            project=project,
            employee=employee,defaults={"allocation_percentage": 100},
            start_date=start_date,
            end_date=end_date
        )

        return redirect("project_list")

    employees = Employee.objects.filter(status = "APPROVED",role = 'EMPLOYEE')

    return render(request, "projects/allocate_employee.html", {
        "project": project,
        "employees": employees
    })
# Allocation Views
class AllocationListView(ManagerRequiredMixin, ListView):
    model = ProjectAllocation
    template_name = 'timesheet/allocation_list.html'
    context_object_name = 'allocations'

    def get_queryset(self):
        return super().get_queryset().select_related('employee__user', 'project')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['pending_requests'] = ProjectAllocationRequest.objects.filter(
            status='PENDING'
        ).select_related('employee__user', 'project')
        context['recent_requests'] = ProjectAllocationRequest.objects.exclude(
            status='PENDING'
        ).select_related('employee__user', 'project', 'reviewed_by')[:10]
        return context

class AllocationCreateView(ManagerRequiredMixin, AjaxTemplateMixin, CreateView):
    model = ProjectAllocation
    form_class = AllocationForm
    template_name = 'timesheet/form_page.html'
    success_url = reverse_lazy('allocation_list')

class AllocationUpdateView(ManagerRequiredMixin, AjaxTemplateMixin, UpdateView):
    model = ProjectAllocation
    form_class = AllocationForm
    template_name = 'timesheet/form_page.html'
    success_url = reverse_lazy('allocation_list')

class AllocationDeleteView(ManagerRequiredMixin, DeleteView):
    model = ProjectAllocation
    template_name = 'timesheet/entry_confirm_delete.html'
    success_url = reverse_lazy('allocation_list')

# Allocation Request Views
class ProjectAllocationRequestCreateView(LoginRequiredMixin, AjaxTemplateMixin, CreateView):
    model = ProjectAllocationRequest
    form_class = ProjectAllocationRequestForm
    template_name = 'timesheet/form_page.html'
    success_url = reverse_lazy('timesheet_list')

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        employee = getattr(self.request.user, 'employee', None)
        kwargs['employee'] = employee
        return kwargs

    def get_initial(self):
        initial = super().get_initial()
        project_id = self.kwargs.get('project_id') or self.request.GET.get('project')
        if project_id:
            initial['project'] = project_id
        return initial

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['title'] = 'Request Project Access'
        context['is_allocation_request'] = True
        return context

    def form_valid(self, form):
        employee = getattr(self.request.user, 'employee', None)
        if not employee:
            messages.error(self.request, "Employee profile not found.")
            return redirect('dashboard')
        self.object = form.save(commit=False)
        self.object.employee = employee
        self.object.status = 'PENDING'
        self.object.save()

        if self.request.headers.get('x-requested-with') == 'XMLHttpRequest':
            return JsonResponse({
                'success': True,
                'message': f"Access request for {self.object.project.name} sent to Admin!",
                'project_id': self.object.project.id
            })
        messages.success(self.request, f"Access request for {self.object.project.name} sent to Admin!")
        return redirect(self.request.META.get('HTTP_REFERER', 'project_list'))


@login_required
def approve_allocation_request(request, pk):
    is_admin = request.user.is_superuser or (
        hasattr(request.user, 'employee') and request.user.employee.role in ['ADMIN', 'MANAGER']
    )
    if not is_admin:
        return JsonResponse({'success': False, 'message': 'Permission denied.'}, status=403)

    alloc_req = get_object_or_404(ProjectAllocationRequest, pk=pk)
    if request.method == 'POST':
        alloc_req.status = 'APPROVED'
        alloc_req.reviewed_by = request.user
        alloc_req.reviewed_at = timezone.now()
        alloc_req.save()

        # Create or update ProjectAllocation
        start_date = timezone.now().date()
        end_date = alloc_req.project.end_date or (start_date + timedelta(days=90))
        if end_date < start_date:
            end_date = start_date + timedelta(days=90)

        existing_alloc = ProjectAllocation.objects.filter(
            employee=alloc_req.employee,
            project=alloc_req.project,
            start_date=start_date
        ).first()

        if not existing_alloc:
            ProjectAllocation.objects.create(
                employee=alloc_req.employee,
                project=alloc_req.project,
                role_in_project='Team Member',
                start_date=start_date,
                end_date=end_date,
                allocation_percentage=100.00
            )

        user_name = alloc_req.employee.user.get_full_name() or alloc_req.employee.user.username
        if request.headers.get('x-requested-with') == 'XMLHttpRequest':
            return JsonResponse({
                'success': True,
                'message': f"Approved {user_name} for {alloc_req.project.name}!"
            })
        messages.success(request, f"Approved {user_name} for {alloc_req.project.name}!")
        return redirect(request.META.get('HTTP_REFERER', 'allocation_list'))

    return JsonResponse({'success': False, 'message': 'Invalid request method.'}, status=405)


@login_required
def reject_allocation_request(request, pk):
    is_admin = request.user.is_superuser or (
        hasattr(request.user, 'employee') and request.user.employee.role in ['ADMIN', 'MANAGER']
    )
    if not is_admin:
        return JsonResponse({'success': False, 'message': 'Permission denied.'}, status=403)

    alloc_req = get_object_or_404(ProjectAllocationRequest, pk=pk)
    if request.method == 'POST':
        alloc_req.status = 'REJECTED'
        alloc_req.reviewed_by = request.user
        alloc_req.reviewed_at = timezone.now()
        alloc_req.admin_notes = request.POST.get('admin_notes', '')
        alloc_req.save()

        user_name = alloc_req.employee.user.get_full_name() or alloc_req.employee.user.username
        if request.headers.get('x-requested-with') == 'XMLHttpRequest':
            return JsonResponse({
                'success': True,
                'message': f"Rejected allocation request for {user_name}."
            })
        messages.info(request, f"Rejected allocation request for {user_name}.")
        return redirect(request.META.get('HTTP_REFERER', 'allocation_list'))

    return JsonResponse({'success': False, 'message': 'Invalid request method.'}, status=405)


@login_required
def project_allocation_requests(request, project_id):
    is_admin = request.user.is_superuser or (
        hasattr(request.user, 'employee') and request.user.employee.role in ['ADMIN', 'MANAGER']
    )
    if not is_admin:
        return HttpResponseForbidden("Permission denied.")

    project = get_object_or_404(Project, pk=project_id)
    requests = ProjectAllocationRequest.objects.filter(
        project=project
    ).select_related('employee__user', 'reviewed_by').order_by('-created_at')

    template = 'timesheet/project_allocation_requests_modal.html' if (
        request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.GET.get('modal')
    ) else 'timesheet/project_allocation_requests_page.html'

    return render(request, template, {
        'project': project,
        'requests': requests,
        'pending_count': requests.filter(status='PENDING').count()
    })


@login_required
def allocation_requests_list(request):
    is_admin = request.user.is_superuser or (
        hasattr(request.user, 'employee') and request.user.employee.role in ['ADMIN', 'MANAGER']
    )
    if not is_admin:
        return HttpResponseForbidden("Permission denied.")

    all_reqs = ProjectAllocationRequest.objects.select_related(
        'employee__user', 'project', 'reviewed_by'
    ).order_by('-created_at')

    status_filter = request.GET.get('status', 'PENDING')
    if status_filter in ['PENDING', 'APPROVED', 'REJECTED']:
        requests = all_reqs.filter(status=status_filter)
    else:
        requests = all_reqs

    return render(request, 'timesheet/allocation_requests_list.html', {
        'requests': requests,
        'status_filter': status_filter,
        'total_pending': all_reqs.filter(status='PENDING').count(),
        'total_approved': all_reqs.filter(status='APPROVED').count(),
        'total_rejected': all_reqs.filter(status='REJECTED').count(),
    })


# # Timesheet Views
# class TimesheetListView(LoginRequiredMixin, ListView):
#     model = TimesheetEntry
#     template_name = 'timesheet/timesheet_list.html'
#     context_object_name = 'entries'
#     paginate_by = 15

#     def get_queryset(self):
#         queryset = super().get_queryset()
#         user_employee = self.request.user.employee

#         if user_employee.role == 'EMPLOYEE':
#             queryset = queryset.filter(employee=user_employee)

#         # Filtering
#         project_id = self.request.GET.get('project')
#         if project_id:
#             queryset = queryset.filter(project_id=project_id)

#         employee_id = self.request.GET.get('employee')
#         if employee_id and user_employee.role in ['ADMIN', 'MANAGER']:
#             queryset = queryset.filter(employee_id=employee_id)

#         start_date = self.request.GET.get('start_date')
#         if start_date:
#             queryset = queryset.filter(date__gte=start_date)

#         end_date = self.request.GET.get('end_date')
#         if end_date:
#             queryset = queryset.filter(date__lte=end_date)

#         return queryset.select_related('project', 'employee__user').order_by('-date')

#     def get_context_data(self, **kwargs):
#         context = super().get_context_data(**kwargs)
#         user_employee = self.request.user.employee

#         if user_employee.role in ['ADMIN', 'MANAGER']:
#             context['all_employees'] = Employee.objects.select_related('user').all()
#             context['all_projects'] = Project.objects.all()
#         else:
#             context['all_projects'] = Project.objects.filter(allocations__employee=user_employee).distinct()

#         return context

# class TimesheetCreateView(LoginRequiredMixin, AjaxTemplateMixin, CreateView):
#     model = TimesheetEntry
#     form_class = TimesheetEntryForm
#     template_name = 'timesheet/form_page.html'
#     success_url = reverse_lazy('timesheet_list')

#     def get_form_kwargs(self):
#         kwargs = super().get_form_kwargs()
#         kwargs['employee'] = self.request.user.employee
#         return kwargs

#     def form_valid(self, form):
#         form.instance.employee = self.request.user.employee
#         return super().form_valid(form)

# class TimesheetUpdateView(LoginRequiredMixin, UserPassesTestMixin, AjaxTemplateMixin, UpdateView):
#     model = TimesheetEntry
#     form_class = TimesheetEntryForm
#     template_name = 'timesheet/form_page.html'
#     success_url = reverse_lazy('timesheet_list')

#     def test_func(self):
#         obj = self.get_object()
#         return obj.employee == self.request.user.employee or self.request.user.employee.role in ['ADMIN', 'MANAGER']

#     def get_form_kwargs(self):
#         kwargs = super().get_form_kwargs()
#         kwargs['employee'] = self.request.user.employee
#         return kwargs

# class TimesheetDeleteView(LoginRequiredMixin, UserPassesTestMixin, DeleteView):
#     model = TimesheetEntry
#     template_name = 'timesheet/entry_confirm_delete.html'
#     success_url = reverse_lazy('timesheet_list')

#     def test_func(self):
#         obj = self.get_object()
#         return obj.employee == self.request.user.employee or self.request.user.employee.role in ['ADMIN', 'MANAGER']
from django.views.generic import ListView, CreateView, UpdateView, DeleteView
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.urls import reverse_lazy
from django.db.models import Sum
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone

from .models import TimesheetEntry, Employee, Project
from .forms import TimesheetEntryForm


# =========================
# TIMESHEET LIST
# =========================
# class TimesheetListView(LoginRequiredMixin, ListView):
#     model = TimesheetEntry
#     template_name = 'timesheet/timesheet_list.html'
#     context_object_name = 'entries'
#     paginate_by = 15

#     def get_queryset(self):
#         user = self.request.user
#         user_employee = getattr(user, "employee", None)

#         queryset = TimesheetEntry.objects.select_related(
#             'project',
#             'employee__user'
#         )

#         # Employee restriction
#         if user_employee and user_employee.role == 'EMPLOYEE':
#             queryset = queryset.filter(employee=user_employee)

#         # Filters
#         project_id = self.request.GET.get('project')
#         if project_id:
#             queryset = queryset.filter(project_id=project_id)

#         employee_id = self.request.GET.get('employee')
#         if employee_id and user_employee and user_employee.role in ['ADMIN', 'MANAGER']:
#             queryset = queryset.filter(employee_id=employee_id)

#         start_date = self.request.GET.get('start_date')
#         if start_date:
#             queryset = queryset.filter(date__gte=start_date)

#         end_date = self.request.GET.get('end_date')
#         if end_date:
#             queryset = queryset.filter(date__lte=end_date)

#         return queryset.order_by('-date')

#     def get_context_data(self, **kwargs):
#         context = super().get_context_data(**kwargs)
#         user = self.request.user
#         user_employee = getattr(user, "employee", None)

#         # Permission flag (clean template usage)
#         context["can_manage"] = (
#             user.is_superuser or
#             (user_employee and user_employee.role in ['ADMIN', 'MANAGER'])
#         )

#         # Employee & Project filter lists
#         if context["can_manage"]:
#             context['all_employees'] = Employee.objects.select_related('user').all()
#             context['all_projects'] = Project.objects.filter(is_archived=False)
#         else:
#             context['all_projects'] = Project.objects.filter(
#                 allocations__employee=user_employee,
#                 is_archived=False
#             ).distinct()

#         # Total Hours
#         context['total_hours'] = self.get_queryset().aggregate(
#             total=Sum('hours')
#         )['total'] or 0

#         return context


# # =========================
# # CREATE
# # =========================
# # class TimesheetCreateView(LoginRequiredMixin, CreateView):
# #     model = TimesheetEntry
# #     form_class = TimesheetEntryForm
# #     template_name = 'timesheet/form_page.html'
# #     success_url = reverse_lazy('timesheet_list')

# #     def get_form_kwargs(self):
# #         kwargs = super().get_form_kwargs()
# #         user_employee = getattr(self.request.user, "employee", None)
# #         if user_employee:
# #             kwargs['employee'] = user_employee
# #         return kwargs

# #     def form_valid(self, form):
# #         user_employee = getattr(self.request.user, "employee", None)
# #         if user_employee:
# #             form.instance.employee = user_employee
# #         return super().form_valid(form)

# from django.urls import reverse_lazy
# from django.template.loader import render_to_string
# from django.http import JsonResponse
# from django.shortcuts import redirect

# class TimesheetCreateView(LoginRequiredMixin, CreateView):
#     model = TimesheetEntry
#     form_class = TimesheetEntryForm
#     template_name = 'timesheet/form_page.html'
#     success_url = reverse_lazy('timesheet_list')

#     def get_form_kwargs(self):
#         kwargs = super().get_form_kwargs()
#         user_employee = getattr(self.request.user, "employee", None)
#         if user_employee:
#             kwargs['employee'] = user_employee
#         return kwargs

#     def form_valid(self, form):
#         user_employee = getattr(self.request.user, "employee", None)
#         if user_employee:
#             form.instance.employee = user_employee

#         self.object = form.save()

#         # ✅ If AJAX → return JSON success
#         if self.request.headers.get('x-requested-with') == 'XMLHttpRequest':
#             return JsonResponse({"success": True})

#         return redirect(self.success_url)

#     def form_invalid(self, form):
#         # ✅ If AJAX → return form HTML again
#         if self.request.headers.get('x-requested-with') == 'XMLHttpRequest':
#             html = render_to_string(
#                 "timesheet/modal_form.html",
#                 {"form": form},
#                 request=self.request
#             )
#             return JsonResponse({"html": html}, status=400)

#         return super().form_invalid(form)

#     def get_template_names(self):
#         # ✅ If AJAX → return only modal form
#         if self.request.headers.get('x-requested-with') == 'XMLHttpRequest':
#             return ["timesheet/modal_form.html"]

#         return [self.template_name]
# =========================
# UPDATE
# =========================
class TimesheetUpdateView(LoginRequiredMixin, UserPassesTestMixin, UpdateView):
    model = TimesheetEntry
    form_class = TimesheetEntryForm
    template_name = 'timesheet/form_page.html'
    success_url = reverse_lazy('timesheet_list')

    def test_func(self):
        obj = self.get_object()
        user_employee = getattr(self.request.user, "employee", None)

        return (
            obj.employee == user_employee or
            (user_employee and user_employee.role in ['ADMIN', 'MANAGER'])
        )

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        user_employee = getattr(self.request.user, "employee", None)
        if user_employee:
            kwargs['employee'] = user_employee
        kwargs['user'] = self.request.user
        return kwargs


# =========================
# DELETE
# =========================
class TimesheetDeleteView(LoginRequiredMixin, UserPassesTestMixin, DeleteView):
    model = TimesheetEntry
    template_name = 'timesheet/entry_confirm_delete.html'
    success_url = reverse_lazy('timesheet_list')

    def test_func(self):
        obj = self.get_object()
        user_employee = getattr(self.request.user, "employee", None)

        return (
            obj.employee == user_employee or
            (user_employee and user_employee.role in ['ADMIN', 'MANAGER'])
        )
# Summary Report
class SummaryReportView(ManagerRequiredMixin, TemplateView):
    template_name = 'timesheet/summary_report.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        default_start = (timezone.now() - timedelta(days=30)).date()
        default_end = timezone.now().date()
        raw_start = self.request.GET.get('start_date', '').strip()
        raw_end = self.request.GET.get('end_date', '').strip()

        try:
            start_dt = datetime.strptime(raw_start, '%Y-%m-%d').date() if raw_start else default_start
        except ValueError:
            messages.warning(self.request, "Invalid start date format. Showing the last 30 days instead.")
            start_dt = default_start

        try:
            end_dt = datetime.strptime(raw_end, '%Y-%m-%d').date() if raw_end else default_end
        except ValueError:
            messages.warning(self.request, "Invalid end date format. Showing up to today instead.")
            end_dt = default_end

        if end_dt < start_dt:
            messages.warning(self.request, "End date cannot be before start date. Dates have been adjusted.")
            start_dt, end_dt = end_dt, start_dt

        start_date = start_dt.strftime('%Y-%m-%d')
        end_date = end_dt.strftime('%Y-%m-%d')

        entries = TimesheetEntry.objects.filter(date__range=[start_dt, end_dt]).select_related('employee__user', 'project')

        context['project_summary'] = entries.values('project__name', 'project__project_code').annotate(
            total_hours=Sum('hours'),
            billable_hours=Sum('hours', filter=models.Q(billable=True)),
            non_billable_hours=Sum('hours', filter=models.Q(billable=False))
        )

        context['employee_summary'] = entries.exclude(employee__isnull=True).values(
            'employee__user__username',
            'employee__user__first_name',
            'employee__user__last_name'
        ).annotate(
            total_hours=Sum('hours')
        )

        context['start_date'] = start_date
        context['end_date'] = end_date

        return context

class ExportCSVView(ManagerRequiredMixin, View):
    def get(self, request):
        start_date = request.GET.get('start_date')
        end_date = request.GET.get('end_date')

        if not start_date or not end_date:
            return HttpResponse("Please provide both start_date and end_date.", status=400)

        entries = TimesheetEntry.objects.filter(date__range=[start_date, end_date]).select_related(
            'employee__user', 'project'
        ).values_list(
            'date', 'employee__user__username', 'project__project_code', 'hours', 'description', 'billable'
        )

        response = HttpResponse(content_type='text/csv')
        response['Content-Disposition'] = f'attachment; filename="timesheet_report_{start_date}_{end_date}.csv"'

        writer = csv.writer(response)
        writer.writerow(['Date', 'Employee', 'Project', 'Hours', 'Description', 'Billable'])
        for entry in entries:
            writer.writerow(entry)

        return response
from django.db.models import Q

class EmployeeListView(ManagerRequiredMixin, ListView):
    model = Employee
    template_name = "employees/employee_list.html"
    context_object_name = "employees"
    paginate_by = 10

    def get_queryset(self):
        queryset = Employee.objects.select_related("user")

        search = self.request.GET.get("search")
        role = self.request.GET.get("role")

        if search:
            queryset = queryset.filter(
                Q(user__first_name__icontains=search) |
                Q(user__last_name__icontains=search) |
                Q(employee_code__icontains=search)
            )

        if role:
            queryset = queryset.filter(role=role)

        return queryset.order_by("-id")
from django.shortcuts import redirect, get_object_or_404


@login_required
@require_POST
def approve_employee(request, pk):
    user = request.user
    emp_user = getattr(user, 'employee', None)
    if not (user.is_superuser or (emp_user and emp_user.role in ['ADMIN', 'MANAGER'])):
        return HttpResponseForbidden("Only Admins and Managers can approve employees.")
    emp = get_object_or_404(Employee, pk=pk)
    emp.status = "APPROVED"
    emp.save()
    messages.success(request, f"Approved {emp.user.get_full_name() or emp.user.username}.")
    return redirect("employee_list")


@login_required
def employee_overview(request, pk):
    user = request.user
    emp_user = getattr(user, 'employee', None)
    if not (user.is_superuser or (emp_user and emp_user.role in ['ADMIN', 'MANAGER'])):
        return HttpResponseForbidden("Only Admins and Managers can view employee overviews.")

    target_emp = get_object_or_404(Employee.objects.select_related('user'), pk=pk)
    today = timezone.now().date()
    week_start = today - timedelta(days=today.weekday())
    week_end = week_start + timedelta(days=6)

    tasks = Task.objects.filter(assigned_to=target_emp).select_related('project', 'milestone').order_by('-id')
    completed_qs = tasks.filter(status='COMPLETED')
    tasks_done = completed_qs.count()
    done_on_time = 0
    for t in completed_qs:
        if not t.due_date or (t.completed_at and t.completed_at.date() <= t.due_date):
            done_on_time += 1
    overdue_count = tasks.filter(due_date__lt=today).exclude(status='COMPLETED').count()

    timesheets = TimesheetEntry.objects.filter(
        employee=target_emp
    ).select_related('project', 'task').order_by('-date', '-id')[:50]
    hours_week = TimesheetEntry.objects.filter(
        employee=target_emp,
        date__gte=week_start,
        date__lte=week_end
    ).aggregate(total=Sum('hours'))['total'] or 0

    return render(request, 'employees/employee_overview.html', {
        'target_emp': target_emp,
        'tasks': tasks,
        'timesheets': timesheets,
        'tasks_done': tasks_done,
        'done_on_time': done_on_time,
        'overdue_count': overdue_count,
        'hours_week': hours_week,
        'today': today,
        'week_start': week_start,
        'week_end': week_end,
    })


@login_required
def update_employee_password(request, pk):
    is_admin = request.user.is_superuser or (
        hasattr(request.user, 'employee') and request.user.employee.role in ['ADMIN', 'MANAGER']
    )
    if not is_admin:
        return JsonResponse({'success': False, 'message': 'Permission denied.'}, status=403)

    emp = get_object_or_404(Employee, pk=pk)
    if request.method == 'POST':
        new_password = request.POST.get('new_password', '').strip()
        if not new_password or len(new_password) < 4:
            return JsonResponse({'success': False, 'message': 'Password must be at least 4 characters.'}, status=400)

        # Update django auth user password
        emp.user.set_password(new_password)
        emp.user.save()

        # Update encrypted password on employee profile
        emp.set_raw_password(new_password)
        emp.save()

        if request.headers.get('x-requested-with') == 'XMLHttpRequest':
            return JsonResponse({
                'success': True,
                'message': f"Password for @{emp.user.username} updated successfully!",
                'new_password': new_password,
                'emp_id': emp.id
            })
        messages.success(request, f"Password for @{emp.user.username} updated successfully!")
        return redirect('employee_list')

    return JsonResponse({'success': False, 'message': 'Invalid request method.'}, status=405)

from django.shortcuts import render, get_object_or_404
from django.http import JsonResponse
from .models import Task, Project, Employee
from django.db.models import Q


from django.shortcuts import render
from django.utils import timezone
from django.db.models import Q
from .models import Task, Project, ProjectAllocation

@login_required
def task_page(request):
    user = request.user
    employee = getattr(user, "employee", None)
    today = timezone.now().date()

   # 👑 SUPERUSER or ADMIN or MANAGER → ALL tasks
    if user.is_superuser or not employee or employee.role in ["ADMIN", "MANAGER"]:
        tasks = Task.objects.select_related("project", "assigned_to")\
                            .order_by('-id')

        projects = Project.objects.all()

    # 👤 EMPLOYEE → ONLY assigned tasks
    else:
        # tasks = Task.objects.select_related("project", "assigned_to")\
        #                     .filter(assigned_to=employee)\
        #                     .order_by('-id')

        # projects = Project.objects.filter(tasks__assigned_to=employee).distinct()
        tasks = Task.objects.select_related("project", "assigned_to").filter(
            Q(assigned_to=employee) | Q(created_by=user)
        ).order_by('-id')

        projects = Project.objects.filter(
            Q(tasks__assigned_to=employee) | Q(tasks__created_by=user)
        ).distinct()
    return render(request, "tasks/task_list.html", {
        "tasks": tasks,
        "projects": projects
    })

class TaskDetailView(LoginRequiredMixin, DetailView):
    model = Task
    template_name = "tasks/task_detail.html"
    context_object_name = "task"

    def get_queryset(self):
        user = self.request.user
        employee = getattr(user, "employee", None)

        # 👑 ADMIN / MANAGER / SUPERUSER → can view all
        if user.is_superuser or not employee or employee.role in ["ADMIN", "MANAGER"]:
            return Task.objects.select_related("project", "assigned_to", "milestone")

        # 👤 EMPLOYEE → only assigned or created tasks
        return Task.objects.select_related("project", "assigned_to", "milestone").filter(
            Q(assigned_to=employee) | Q(created_by=user)
        )
@login_required
def task_list(request):

    search = request.GET.get("search")
    project = request.GET.get("project")

    tasks = Task.objects.select_related("project","milestone", "assigned_to")

    if search:
        tasks = tasks.filter(
            Q(title__icontains=search) |
            Q(description__icontains=search)
        )

    if project:
        tasks = tasks.filter(project_id=project)

    data = []

    for t in tasks:
        data.append({
            "id": t.id,
            "title": t.title,
            "project": t.project.name,
            "milestone": t.milestone.name if t.milestone else "",
            "employee": t.assigned_to.user.username if t.assigned_to else "",
            "status": t.status,
        })

    return JsonResponse(data, safe=False)


# def task_create(request):
#     if request.method == "POST":

#         task = Task(
#             title=request.POST.get("title"),
#             project_id=request.POST.get("project"),
#             assigned_to_id=request.POST.get("assigned_to") or None,
#             status=request.POST.get("status"),
#             estimated_hours=request.POST.get("estimated_hours") or 0,
#             description=request.POST.get("description") or ""
#         )

#         task.full_clean()
#         task.save()

#         return JsonResponse({
#             "success": True,
#             "redirect": "/tasks/"   # Task list page URL
#         })

#     projects = Project.objects.all()

#     # Only employees
#     employees = Employee.objects.filter(role="EMPLOYEE", is_active=True)

#     return render(request, "tasks/task_form.html", {
#         "projects": projects,
#         "employees": employees
#     })
# class TaskCreateView(LoginRequiredMixin, CreateView):
#     model = Task
#     form_class = TaskForm
#     template_name = "tasks/modal_form.html"
#     success_url = reverse_lazy("task_page")

#     def form_valid(self, form):
#         self.object = form.save()

#         if self.request.headers.get("X-Requested-With") == "XMLHttpRequest":
#             return JsonResponse({
#                 "success": True,
#                 "redirect": reverse("task_page")
#             })

#         return redirect(self.success_url)

#     def form_invalid(self, form):
#         if self.request.headers.get("X-Requested-With") == "XMLHttpRequest":
#             html = render_to_string(
#                 "tasks/modal_form.html",
#                 {"form": form},
#                 request=self.request
#             )
#             return JsonResponse({"html": html}, status=400)

#         return super().form_invalid(form)

#     def get_template_names(self):
#         if self.request.headers.get("X-Requested-With") == "XMLHttpRequest":
#             return ["tasks/modal_form.html"]
#         return [self.template_name]
from django.http import JsonResponse
from django.shortcuts import redirect
from django.urls import reverse, reverse_lazy
from django.template.loader import render_to_string
from django.contrib.auth.mixins import LoginRequiredMixin
from django.views.generic import CreateView


class TaskCreateView(LoginRequiredMixin, CreateView):
    model = Task
    form_class = TaskForm
    template_name = "tasks/modal_form.html"
    success_url = reverse_lazy("task_page")
    def get_initial(self):
        initial = super().get_initial()
        project_id = self.request.GET.get("project")  # get project from query string
        if project_id:
            initial["project"] = project_id
        return initial
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["milestones"] = Milestone.objects.select_related("project")
        return context
    def form_valid(self, form):
        self.object = form.save(commit=False)  # ✅ don't save yet
        self.object.created_by = self.request.user  # ✅ assign logged-in user
        self.object.save()  # now save
        # handle multiple images
        images = self.request.FILES.getlist("images")

        for img in images:
            TaskImage.objects.create(
                task=self.object,
                image=img
            )

        if self.request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return JsonResponse({
                "success": True,
                "task_id": self.object.id,
                "task_name": str(self.object)
            })

        return redirect(self.success_url)

    def form_invalid(self, form):
        if self.request.headers.get("X-Requested-With") == "XMLHttpRequest":
            html = render_to_string(
                "tasks/modal_form.html",
                {"form": form},
                request=self.request
            )
            return JsonResponse({"html": html}, status=400)

        return super().form_invalid(form)

    def get_template_names(self):
        if self.request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return ["tasks/modal_form.html"]
        return [self.template_name]
class TaskUpdateView(LoginRequiredMixin, UpdateView):
    model = Task
    form_class = TaskForm
    template_name = "tasks/modal_form.html"
    success_url = reverse_lazy("task_page")
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["milestones"] = Milestone.objects.select_related("project")
        return context
    def form_valid(self, form):
        self.object = form.save()
        images = self.request.FILES.getlist("images")

        for img in images:
            TaskImage.objects.create(
                task=self.object,
                image=img
            )

        if self.request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return JsonResponse({
                "success": True,
                "redirect": reverse("task_page")
            })

        return redirect(self.success_url)

    def form_invalid(self, form):
        # Print form errors in terminal
        print("FORM ERRORS:", form.errors)
        if self.request.headers.get("X-Requested-With") == "XMLHttpRequest":
            html = render_to_string(
                "tasks/modal_form.html",
                {"form": form},
                request=self.request
            )
            return JsonResponse({"html": html}, status=400)

        return super().form_invalid(form)

    def get_template_names(self):
        if self.request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return ["tasks/modal_form.html"]
        return [self.template_name]

@login_required
def task_delete(request, id):

    task = get_object_or_404(Task, id=id)
    task.delete()

    return JsonResponse({"status": "deleted"})

from django.views.generic import ListView, CreateView
from django.http import JsonResponse
from django.template.loader import render_to_string
from .models import TimesheetEntry
from .forms import TimesheetEntryForm


from django.views.generic import ListView
from django.utils import timezone
from django.db.models import Q
from .models import TimesheetEntry, Project, ProjectAllocation

class TimesheetListView(LoginRequiredMixin, ListView):
    model = TimesheetEntry
    template_name = "timesheet/list.html"
    context_object_name = "entries"
    paginate_by = 10  # optional

    def get_queryset(self):
        user = self.request.user
        employee = getattr(user, 'employee', None)

        # Base queryset with related objects
        qs = TimesheetEntry.objects.select_related("employee__user", "project", "task")

        # Admin / Manager / Superuser → see all entries
        if user.is_superuser or (employee and employee.role in ['ADMIN', 'MANAGER']):
            pass  # leave qs as all entries
        elif employee:
            # Employee → see all their own logged entries
            qs = qs.filter(employee=employee)
        else:
            qs = TimesheetEntry.objects.none()

        # Optional project filter from GET
        project_id = self.request.GET.get("project")
        if project_id:
            qs = qs.filter(project_id=project_id)

        return qs.order_by("-date")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        employee = getattr(user, 'employee', None)

        # Projects for filter dropdown
        if user.is_superuser or (employee and employee.role in ['ADMIN', 'MANAGER']):
            context['all_projects'] = Project.objects.filter(is_archived=False)
            context['all_employees'] = Employee.objects.filter(status='APPROVED')
            context['can_manage'] = True
        elif employee:
            allocated_projects = ProjectAllocation.objects.filter(
                employee=employee
            ).values_list('project_id', flat=True)
            context['all_projects'] = Project.objects.filter(id__in=allocated_projects, is_archived=False)
            context['all_employees'] = None
            context['can_manage'] = False
        else:
            context['all_projects'] = Project.objects.none()
            context['all_employees'] = None
            context['can_manage'] = False

        return context

# class TimesheetCreateView(LoginRequiredMixin, CreateView):
#     model = TimesheetEntry
#     form_class = TimesheetEntryForm
#     template_name = "timesheet/modal_form.html"
#     success_url = reverse_lazy('timesheet_list')  # redirect after non-AJAX submit

#     def get_form_kwargs(self):
#         kwargs = super().get_form_kwargs()
#         user_employee = getattr(self.request.user, "employee", None)
#         kwargs['employee'] = user_employee
#         return kwargs

#     def form_valid(self, form):
#         user_employee = getattr(self.request.user, "employee", None)

#         if not user_employee:
#             return JsonResponse({"error": "Employee profile not found"}, status=400)

#         obj = form.save(commit=False)
#         obj.employee = user_employee
#         obj.save()

#         # Return JSON for AJAX
#         if self.request.headers.get("x-requested-with") == "XMLHttpRequest":
#             return JsonResponse({"success": True})
#         return redirect(self.success_url)   # ✅ REQUIRED
#         # Normal POST fallback
#         # return super().form_valid(form)

#     def form_invalid(self, form):
#         if self.request.headers.get("x-requested-with") == "XMLHttpRequest":
#             context = self.get_context_data(form=form)
#             html = render_to_string("timesheet/modal_form.html", context, request=self.request)
#             return JsonResponse({"success": False, "html": html}, status=400)
#         return super().form_invalid(form)

#     def get_template_names(self):
#         if self.request.headers.get("X-Requested-With") == "XMLHttpRequest":
#             return ["timesheet/modal_form.html"]
#         return [self.template_name]
class TimesheetCreateView(LoginRequiredMixin, CreateView):
    model = TimesheetEntry
    form_class = TimesheetEntryForm
    template_name = "timesheet/modal_form.html"
    success_url = reverse_lazy('timesheet_list')

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        employee = getattr(self.request.user, "employee", None)
        if not employee and self.request.user.is_authenticated:
            employee, _ = Employee.objects.get_or_create(
                user=self.request.user,
                defaults={'role': 'ADMIN', 'status': 'APPROVED'}
            )
        kwargs['employee'] = employee
        kwargs['user'] = self.request.user

        initial = kwargs.get('initial', {}).copy()
        if 'task' in self.request.GET:
            try:
                task_id = int(self.request.GET.get('task'))
                initial['task'] = task_id
                task_obj = Task.objects.select_related('project').filter(id=task_id).first()
                if task_obj:
                    initial['project'] = task_obj.project_id
            except (ValueError, TypeError):
                pass

        if 'project' in self.request.GET and 'project' not in initial:
            try:
                initial['project'] = int(self.request.GET.get('project'))
            except (ValueError, TypeError):
                pass

        if 'date' in self.request.GET:
            initial['date'] = self.request.GET.get('date')

        kwargs['initial'] = initial
        return kwargs

    def form_valid(self, form):
        user_employee = getattr(self.request.user, "employee", None)
        if not user_employee and self.request.user.is_authenticated:
            user_employee, _ = Employee.objects.get_or_create(
                user=self.request.user,
                defaults={'role': 'ADMIN', 'status': 'APPROVED'}
            )

        if not user_employee:
            return JsonResponse({"error": "Employee profile not found"}, status=400)

        self.object = form.save(commit=False)
        self.object.employee = user_employee
        self.object.save()

        if self.request.headers.get("x-requested-with") == "XMLHttpRequest":
            return JsonResponse({"success": True})

        return redirect(self.success_url)

    def form_invalid(self, form):
        if self.request.headers.get("x-requested-with") == "XMLHttpRequest":
            context = self.get_context_data(form=form)
            html = render_to_string("timesheet/modal_form.html", context, request=self.request)
            return JsonResponse({"success": False, "html": html}, status=400)

        return super().form_invalid(form)
# def tasks_by_project(request, project_id):
#     tasks = Task.objects.filter(project_id=project_id)
#     data = {
#         "tasks": [{"id": t.id, "name": t.name} for t in tasks]
#     }
#     return JsonResponse(data)
@login_required
def tasks_by_project(request, project_id):
    try:
        tasks = Task.objects.filter(project_id=project_id).exclude(status='COMPLETED').values('id', 'title')
        return JsonResponse({'tasks': list(tasks)})
    except Task.DoesNotExist:
        return JsonResponse({'tasks': []})
    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)


@login_required
def milestone_list(request):
    milestones = Milestone.objects.select_related("project").order_by("due_date")
    projects = Project.objects.filter(milestones__isnull=False).distinct().order_by("name")
    return render(request, "milestones/milestone_list.html", {
        "milestones": milestones,
        "projects": projects,
        "today": timezone.now().date(),
    })


@login_required
def milestone_create(request):
    user = request.user
    emp = getattr(user, 'employee', None)
    is_admin = user.is_superuser or (emp and emp.role in ['ADMIN', 'MANAGER'])
    if not is_admin:
        return HttpResponseForbidden("Only Admins and Managers can create milestones.")

    form = MilestoneForm(request.POST or None)

    if form.is_valid():
        form.save()
        return redirect("milestone_list")

    return render(request, "milestones/milestone_form.html", {"form": form})


@login_required
def milestone_update(request, pk):
    milestone = get_object_or_404(Milestone, pk=pk)
    user = request.user
    emp = getattr(user, 'employee', None)
    is_admin = user.is_superuser or (emp and emp.role in ['ADMIN', 'MANAGER'])
    if not is_admin:
        return HttpResponseForbidden("Only Admins and Managers can edit milestones.")

    form = MilestoneForm(request.POST or None, instance=milestone)

    if form.is_valid():
        form.save()
        return redirect("milestone_list")

    return render(request, "milestones/milestone_form.html", {"form": form})


@login_required
def milestone_delete(request, pk):
    milestone = get_object_or_404(Milestone, pk=pk)
    user = request.user
    emp = getattr(user, 'employee', None)
    is_admin = user.is_superuser or (emp and emp.role in ['ADMIN', 'MANAGER'])
    if not is_admin:
        return HttpResponseForbidden("Only Admins and Managers can delete milestones.")

    if request.method == "POST":
        milestone.delete()
        return redirect("milestone_list")

    return render(request, "confirm_delete.html", {"object": milestone})
@login_required
def milestones_by_project(request, project_id):

    milestones = Milestone.objects.filter(project_id=project_id)

    data = {
        "milestones": [
            {
                "id": m.id,
                "name": m.name
            }
            for m in milestones
        ]
    }

    return JsonResponse(data)
@login_required
def employees_by_project(request, project_id):

    allocations = ProjectAllocation.objects.select_related(
        "employee__user"
    ).filter(project_id=project_id)

    data = {
        "employees": [
            {
                "id": a.employee.id,
                "name": a.employee.user.get_full_name() or a.employee.user.username
            }
            for a in allocations
        ]
    }

    return JsonResponse(data)

from django.views.decorators.http import require_POST

@require_POST
@login_required
def delete_task_image(request, pk):

    image = TaskImage.objects.get(pk=pk)
    image.delete()

    return JsonResponse({"success": True})
from datetime import date

@login_required
def project_milestones(request, pk):
    project = get_object_or_404(Project, pk=pk)
    user = request.user
    emp = getattr(user, 'employee', None)
    is_admin = user.is_superuser or (emp and emp.role in ['ADMIN', 'MANAGER'])

    if not project.user_can_view_tab(user, 'milestones'):
        messages.error(request, "Access restricted. You do not have permission to view milestones for this project.")
        return redirect('project_tracker', pk=project.pk)

    milestones = project.milestones.all()
    tab_perms = project.get_user_tab_permissions(user)

    return render(request, "timesheet/milestone_list.html", {
        "project": project,
        "milestones": milestones,
        "today": date.today(),
        "tab_perms": tab_perms,
        "is_admin": is_admin,
    })

@login_required
def project_documents(request, pk):
    project = get_object_or_404(Project, pk=pk)
    user = request.user
    emp = getattr(user, 'employee', None)
    is_admin = user.is_superuser or (emp and emp.role in ['ADMIN', 'MANAGER'])

    if not project.user_can_view_tab(user, 'documents'):
        messages.error(request, "Access restricted. You do not have permission to view documents for this project.")
        return redirect('project_tracker', pk=project.pk)

    documents = project.documents.all()
    tab_perms = project.get_user_tab_permissions(user)

    return render(request, "timesheet/document_list.html", {
        "project": project,
        "documents": documents,
        "tab_perms": tab_perms,
        "is_admin": is_admin,
    })
@login_required
def document_create(request, project_id):

    form = DocumentForm(request.POST or None, request.FILES or None)

    if request.method == "POST":
        if form.is_valid():
            document = form.save(commit=False)
            document.project_id = project_id   # ✅ FIX
            document.save()

            return redirect("project_documents", pk=project_id)

        else:
            print(form.errors)  # 🧪 DEBUG (see errors in terminal)

    return render(request, "document/modal_form.html", {
        "form": form
    })

# views.py
from .utils import generate_all_posters

@login_required
def create_poster(request):
    user = request.user
    emp = getattr(user, 'employee', None)
    if not (user.is_superuser or (emp and emp.role in ['ADMIN', 'MANAGER'])):
        return HttpResponseForbidden("Only Admins and Managers can access Poster Generator.")
    if request.method == 'POST':
        form = PosterForm(request.POST, request.FILES)
        if form.is_valid():
            poster = form.save()
            generate_all_posters(poster)
            return redirect('poster_detail', pk=poster.id)
    else:
        form = PosterForm()

    # ✅ ALWAYS return response
    return render(request, 'poster/create_poster.html', {'form': form})
@login_required
def poster_detail(request, pk):
    user = request.user
    emp = getattr(user, 'employee', None)
    if not (user.is_superuser or (emp and emp.role in ['ADMIN', 'MANAGER'])):
        return HttpResponseForbidden("Only Admins and Managers can access Poster Generator.")
    poster = get_object_or_404(Poster, pk=pk)
    return render(request, 'poster/poster_detail.html', {'poster': poster})
import zipfile

@login_required
def download_all(request, pk):
    user = request.user
    emp = getattr(user, 'employee', None)
    if not (user.is_superuser or (emp and emp.role in ['ADMIN', 'MANAGER'])):
        return HttpResponseForbidden("Only Admins and Managers can access Poster Generator.")
    poster = get_object_or_404(Poster, pk=pk)

    response = HttpResponse(content_type='application/zip')
    response['Content-Disposition'] = 'attachment; filename=posters.zip'

    zip_file = zipfile.ZipFile(response, 'w')

    if poster.instagram_image:
        zip_file.write(poster.instagram_image.path, 'instagram.jpg')

    if poster.whatsapp_image:
        zip_file.write(poster.whatsapp_image.path, 'whatsapp.jpg')

    if poster.facebook_image:
        zip_file.write(poster.facebook_image.path, 'facebook.jpg')

    zip_file.close()
    return response
# views.py
@login_required
def poster_list(request):
    user = request.user
    emp = getattr(user, 'employee', None)
    if not (user.is_superuser or (emp and emp.role in ['ADMIN', 'MANAGER'])):
        return HttpResponseForbidden("Only Admins and Managers can access Poster Generator.")
    posters = Poster.objects.all().order_by('-id')
    return render(request, 'poster/poster_list.html', {'posters': posters})
from django.shortcuts import render, redirect
from .forms import VideoPosterForm
from .utils import generate_video_posters,generate_video_thumbnail


@login_required
def create_video_poster(request):
    user = request.user
    emp = getattr(user, 'employee', None)
    if not (user.is_superuser or (emp and emp.role in ['ADMIN', 'MANAGER'])):
        return HttpResponseForbidden("Only Admins and Managers can access Poster Generator.")
    if request.method == 'POST':
        form = VideoPosterForm(request.POST, request.FILES)

        if form.is_valid():
            poster = form.save()
            # ✅ Generate thumbnail (preview)
            if poster.content_video:
                generate_video_thumbnail(poster)
            # 🔥 Generate video posters
            generate_video_posters(poster)

            return redirect('poster_video_detail', pk=poster.id)
        else:
            print(form.errors)  # DEBUG (remove later)

    else:
        form = VideoPosterForm()

    return render(request, 'poster/create_video.html', {'form': form})
@login_required
def poster_video_detail(request, pk):
    user = request.user
    emp = getattr(user, 'employee', None)
    if not (user.is_superuser or (emp and emp.role in ['ADMIN', 'MANAGER'])):
        return HttpResponseForbidden("Only Admins and Managers can access Poster Generator.")
    poster = get_object_or_404(Poster, pk=pk)
    return render(request, 'poster/poster_video_detail.html', {'poster': poster})
@login_required
def timesheet_day_details(request):
    employee_id = request.GET.get("employee_id")
    date = request.GET.get("date")

    qs = TimesheetEntry.objects.select_related("task")

    if employee_id:
        qs = qs.filter(employee_id=employee_id)

    if date:
        qs = qs.filter(date=date)

    entries = qs

    data = []
    total_hours = 0

    for e in entries:
        data.append({
            "task": e.task.title,
            "hours": float(e.hours),
        })
        total_hours += float(e.hours)

    return JsonResponse({
        "tasks": data,
        "total_hours": total_hours
    })
from django.shortcuts import render
from collections import defaultdict
from .models import TimesheetEntry


from collections import defaultdict
from django.shortcuts import render
from .models import TimesheetEntry, Employee


@login_required
def timesheet_filter_list(request):
    date = request.GET.get("date")
    employee_id = request.GET.get("employee")

    user = request.user

    entries = TimesheetEntry.objects.select_related(
        "employee__user", "project", "task"
    ).all()

    # 🔐 ROLE-BASED FILTER
    if hasattr(user, "employee"):
        emp = user.employee

        if emp.role == "EMPLOYEE":
            # 👉 Only their own data
            entries = entries.filter(employee=emp)

    # 🔍 Filters (only for admin/manager or if dropdown used)
    if date:
        entries = entries.filter(date=date)

    if employee_id:
        entries = entries.filter(employee_id=employee_id)

    # 📊 Grouping
    grouped = defaultdict(lambda: {
        "date": None,
        "employee": "",
        "projects": set(),
        "tasks": [],
        "total_hours": 0
    })

    for e in entries:
        emp_id = e.employee.id if e.employee else 0
        key = (e.date, emp_id)

        grouped[key]["date"] = e.date
        grouped[key]["employee"] = e.employee.user.username if (e.employee and hasattr(e.employee, 'user')) else "User"
        if e.project:
            grouped[key]["projects"].add(e.project.name)
        if e.task and e.task.title:
            grouped[key]["tasks"].append(e.task.title)
        else:
            grouped[key]["tasks"].append("General Work")
        grouped[key]["total_hours"] += float(e.hours)

    grouped_entries = [
        {
            "date": k[0],
            "employee": v["employee"],
            "projects": list(v["projects"]),
            "tasks": v["tasks"],
            "total_hours": v["total_hours"],
        }
        for k, v in sorted(grouped.items(), reverse=True)
    ]

    # 👇 Employee dropdown logic
    if hasattr(user, "employee") and user.employee.role == "EMPLOYEE":
        # 👉 Only show themselves
        all_employees = Employee.objects.filter(id=user.employee.id)
    else:
        # 👉 Admin / Manager → all employees
        all_employees = Employee.objects.select_related("user").filter(
            is_active=True
        ).order_by("user__username")

    return render(request, "timesheet/timesheet_filter_list.html", {
        "grouped_entries": grouped_entries,
        "all_employees": all_employees,
    })


import calendar
from datetime import date, datetime

@login_required
def timesheet_calendar_view(request):
    user = request.user
    today = timezone.now().date()

    try:
        year = int(request.GET.get('year', today.year))
        month = int(request.GET.get('month', today.month))
    except (ValueError, TypeError):
        year = today.year
        month = today.month

    if month < 1:
        month = 12
        year -= 1
    elif month > 12:
        month = 1
        year += 1

    current_employee = getattr(user, 'employee', None)
    employee_id = request.GET.get('employee')

    entries = TimesheetEntry.objects.select_related('project', 'task', 'employee__user').filter(
        date__year=year,
        date__month=month
    )

    if current_employee and current_employee.role == 'EMPLOYEE':
        entries = entries.filter(employee=current_employee)
        selected_employee_id = current_employee.id
    else:
        if employee_id and employee_id.isdigit():
            entries = entries.filter(employee_id=int(employee_id))
            selected_employee_id = int(employee_id)
        else:
            selected_employee_id = current_employee.id if current_employee else None

    # Aggregate daily hours
    daily_hours = {}
    for entry in entries:
        d_str = entry.date.strftime('%Y-%m-%d')
        daily_hours[d_str] = daily_hours.get(d_str, 0.0) + float(entry.hours or 0)

    # Calendar matrix (weeks starting on Sunday)
    cal = calendar.Calendar(firstweekday=6) # 6 = Sunday
    month_days = cal.monthdayscalendar(year, month)

    month_name = calendar.month_name[month]
    
    prev_month = 12 if month == 1 else month - 1
    prev_year = year - 1 if month == 1 else year
    next_month = 1 if month == 12 else month + 1
    next_year = year + 1 if month == 12 else year

    total_month_hours = sum(daily_hours.values())
    logged_days_count = len([h for h in daily_hours.values() if h > 0])

    tot_h_int = int(total_month_hours)
    tot_m_int = int(round((total_month_hours - tot_h_int) * 60))
    total_month_hours_formatted = f"{tot_h_int:02d}:{tot_m_int:02d}"

    calendar_weeks = []
    for week in month_days:
        week_days = []
        for day in week:
            if day == 0:
                week_days.append(None)
            else:
                day_date = date(year, month, day)
                d_str = day_date.strftime('%Y-%m-%d')
                hours = daily_hours.get(d_str, 0.0)

                h_int = int(hours)
                m_int = int(round((hours - h_int) * 60))
                time_formatted = f"{h_int:02d}:{m_int:02d}"

                weekday_idx = day_date.weekday() # 0=Mon ... 5=Sat, 6=Sun
                is_weekend = (weekday_idx in [5, 6])
                is_today = (day_date == today)
                is_past = (day_date < today)

                week_days.append({
                    'day': f"{day:02d}",
                    'day_num': day,
                    'date_str': d_str,
                    'hours': hours,
                    'time_formatted': time_formatted,
                    'is_weekend': is_weekend,
                    'is_today': is_today,
                    'is_past': is_past,
                    'has_hours': hours > 0,
                })
        calendar_weeks.append(week_days)

    all_employees = None
    if not (current_employee and current_employee.role == 'EMPLOYEE'):
        all_employees = Employee.objects.select_related('user').filter(is_active=True).order_by('user__username')

    context = {
        'year': year,
        'month': month,
        'month_name': month_name,
        'prev_month': prev_month,
        'prev_year': prev_year,
        'next_month': next_month,
        'next_year': next_year,
        'calendar_weeks': calendar_weeks,
        'total_month_hours': total_month_hours_formatted,
        'total_month_hours_raw': total_month_hours,
        'logged_days_count': logged_days_count,
        'all_employees': all_employees,
        'selected_employee_id': selected_employee_id,
        'months_list': [
            {'num': 1, 'name': 'January'}, {'num': 2, 'name': 'February'},
            {'num': 3, 'name': 'March'}, {'num': 4, 'name': 'April'},
            {'num': 5, 'name': 'May'}, {'num': 6, 'name': 'June'},
            {'num': 7, 'name': 'July'}, {'num': 8, 'name': 'August'},
            {'num': 9, 'name': 'September'}, {'num': 10, 'name': 'October'},
            {'num': 11, 'name': 'November'}, {'num': 12, 'name': 'December'}
        ],
        'years_list': range(today.year - 2, today.year + 3),
    }

    return render(request, 'timesheet/calendar.html', context)


@login_required
def timesheet_day_modal_view(request):
    date_str = request.GET.get('date')
    employee_id = request.GET.get('employee_id')
    user = request.user

    entries = TimesheetEntry.objects.select_related('project', 'task', 'employee__user')

    if date_str:
        entries = entries.filter(date=date_str)

    if hasattr(user, 'employee') and user.employee.role == 'EMPLOYEE':
        entries = entries.filter(employee=user.employee)
    elif employee_id and employee_id.isdigit():
        entries = entries.filter(employee_id=int(employee_id))

    total_hours = sum(float(e.hours or 0) for e in entries)
    tot_h_int = int(total_hours)
    tot_m_int = int(round((total_hours - tot_h_int) * 60))
    total_hours_formatted = f"{tot_h_int:02d}:{tot_m_int:02d}"

    return render(request, 'timesheet/day_modal.html', {
        'date_str': date_str,
        'entries': entries,
        'total_hours': total_hours,
        'total_hours_formatted': total_hours_formatted,
    })


# ==============================================================================
# TABULAR IMPORT HELPERS & VIEWS (TASKS & TIMESHEETS)
# ==============================================================================

def parse_tabular_file(uploaded_file):
    """
    Parses an uploaded CSV or Excel (.xlsx, .xls) file into a list of row dicts
    with lowercase, underscore-normalized keys.
    """
    filename = uploaded_file.name.lower()
    rows = []

    if filename.endswith('.xlsx') or filename.endswith('.xls'):
        try:
            import openpyxl
            wb = openpyxl.load_workbook(uploaded_file, data_only=True)
            sheet = wb.active
            all_values = list(sheet.iter_rows(values_only=True))
            if not all_values:
                return rows

            raw_headers = all_values[0]
            headers = []
            for h in raw_headers:
                if h is not None:
                    headers.append(str(h).strip().lower().replace(' ', '_').replace('-', '_'))
                else:
                    headers.append('')

            for r in all_values[1:]:
                if not any(v is not None and str(v).strip() != '' for v in r):
                    continue
                row_dict = {}
                for idx, val in enumerate(r):
                    if idx < len(headers) and headers[idx]:
                        if isinstance(val, (datetime, date)):
                            row_dict[headers[idx]] = val.strftime('%Y-%m-%d')
                        elif val is not None:
                            row_dict[headers[idx]] = str(val).strip()
                        else:
                            row_dict[headers[idx]] = ''
                rows.append(row_dict)
            return rows
        except Exception as e:
            raise ValueError(f"Failed to read Excel file: {str(e)}")

    # Treat as CSV
    content = uploaded_file.read()
    try:
        text = content.decode('utf-8-sig')
    except UnicodeDecodeError:
        try:
            text = content.decode('utf-8')
        except UnicodeDecodeError:
            text = content.decode('latin-1', errors='replace')

    reader = csv.reader(io.StringIO(text))
    try:
        raw_headers = next(reader)
    except StopIteration:
        return rows

    headers = [str(h).strip().lower().replace(' ', '_').replace('-', '_') for h in raw_headers if h is not None]
    for r in reader:
        if not any(v.strip() != '' for v in r):
            continue
        row_dict = {}
        for idx, val in enumerate(r):
            if idx < len(headers) and headers[idx]:
                row_dict[headers[idx]] = str(val).strip()
        rows.append(row_dict)

    return rows


def parse_date_string(date_val):
    """
    Safely parses common date formats into a date object.
    """
    if not date_val:
        return None
    if isinstance(date_val, datetime):
        return date_val.date()
    if isinstance(date_val, date):
        return date_val

    date_str = str(date_val).strip()
    if not date_str:
        return None
    if ' ' in date_str:
        date_str = date_str.split(' ')[0]

    formats = ['%Y-%m-%d', '%d-%m-%Y', '%d/%m/%Y', '%Y/%m/%d', '%m/%d/%Y', '%d.%m.%Y', '%Y.%m.%d']
    for fmt in formats:
        try:
            return datetime.strptime(date_str, fmt).date()
        except ValueError:
            pass
    return None


def parse_decimal_value(val, default=0.0):
    """
    Safely parses decimal/float values.
    """
    if val is None or str(val).strip() == '':
        return default
    try:
        cleaned = str(val).strip().replace(',', '.')
        return float(cleaned)
    except (ValueError, TypeError):
        return None


def parse_bool_value(val, default=True):
    """
    Parses boolean representations from strings.
    """
    if val is None or str(val).strip() == '':
        return default
    s = str(val).strip().lower()
    if s in ['true', '1', 'yes', 'y', 't', 'billable']:
        return True
    if s in ['false', '0', 'no', 'n', 'f', 'non-billable']:
        return False
    return default


# ------------------------------------------------------------------------------
# TASK IMPORT & TEMPLATE DOWNLOAD
# ------------------------------------------------------------------------------

@login_required
def task_import_template(request):
    """
    Downloads a sample template (CSV or Excel) for importing tasks.
    Pre-populates sample rows with existing project codes and employees.
    """
    format_type = request.GET.get('format', 'csv').lower()

    headers = [
        'project_code',
        'title',
        'description',
        'milestone',
        'assigned_to',
        'status',
        'estimated_hours',
        'due_date'
    ]

    sample_proj = Project.objects.filter(is_archived=False).first()
    proj_code = sample_proj.project_code if sample_proj else 'PRJ-001'

    sample_emp = Employee.objects.filter(is_active=True).first()
    emp_code = sample_emp.employee_code if sample_emp else 'EMP-2026-0001'

    sample_milestone = Milestone.objects.filter(project=sample_proj).first() if sample_proj else None
    milestone_name = sample_milestone.name if sample_milestone else ''

    due_sample_1 = (timezone.now() + timedelta(days=7)).strftime('%Y-%m-%d')
    due_sample_2 = (timezone.now() + timedelta(days=14)).strftime('%Y-%m-%d')

    sample_rows = [
        [
            proj_code,
            'Design Homepage & Navigation UI',
            'Create high fidelity responsive layouts and components',
            milestone_name,
            emp_code,
            'PENDING',
            '8.00',
            due_sample_1
        ],
        [
            proj_code,
            'Build API Authentication Endpoints',
            'Implement JWT token login, token refresh, and permissions',
            milestone_name,
            emp_code,
            'IN_PROGRESS',
            '12.50',
            due_sample_2
        ]
    ]

    if format_type == 'xlsx':
        import openpyxl
        from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
        from openpyxl.utils import get_column_letter

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Tasks Template"

        ws.append(headers)
        for row in sample_rows:
            ws.append(row)

        header_font = Font(bold=True, color="FFFFFF", size=11)
        header_fill = PatternFill("solid", fgColor="2A3830")
        thin_border = Border(
            left=Side(style='thin', color='E2E8F0'),
            right=Side(style='thin', color='E2E8F0'),
            top=Side(style='thin', color='E2E8F0'),
            bottom=Side(style='thin', color='E2E8F0')
        )

        for col_idx in range(1, len(headers) + 1):
            cell = ws.cell(row=1, column=col_idx)
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = Alignment(horizontal='center', vertical='center')
            col_letter = get_column_letter(col_idx)
            ws.column_dimensions[col_letter].width = 22

        response = HttpResponse(content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        response['Content-Disposition'] = 'attachment; filename="task_import_template.xlsx"'
        wb.save(response)
        return response

    # CSV by default
    response = HttpResponse(content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = 'attachment; filename="task_import_template.csv"'
    writer = csv.writer(response)
    writer.writerow(headers)
    for row in sample_rows:
        writer.writerow(row)
    return response


@login_required
def task_import(request):
    """
    Handles task import via CSV or Excel file upload.
    Supports modal display and full page fallback.
    """
    is_modal = request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.GET.get('modal') == '1'

    if request.method == 'POST':
        form = ImportFileForm(request.POST, request.FILES)
        if form.is_valid():
            uploaded_file = request.FILES['file']
            try:
                rows = parse_tabular_file(uploaded_file)
            except Exception as e:
                messages.error(request, f"Error reading file: {str(e)}")
                return redirect('task_page')

            if not rows:
                messages.warning(request, "The uploaded file contains no data rows.")
                return redirect('task_page')

            success_count = 0
            errors = []

            for row_idx, row in enumerate(rows, start=2): # Header is row 1
                proj_val = (
                    row.get('project_code') or
                    row.get('project') or
                    row.get('project_id') or
                    row.get('project_name') or ''
                ).strip()

                title = (
                    row.get('title') or
                    row.get('task_title') or
                    row.get('task_name') or
                    row.get('name') or
                    row.get('task') or ''
                ).strip()

                if not proj_val:
                    errors.append(f"Row {row_idx}: Project code or name is required.")
                    continue

                if not title:
                    errors.append(f"Row {row_idx}: Task title is required.")
                    continue

                proj = Project.objects.filter(
                    Q(project_code__iexact=proj_val) | Q(name__iexact=proj_val)
                ).first()
                if not proj:
                    errors.append(f"Row {row_idx}: Project '{proj_val}' does not exist.")
                    continue

                # Milestone (optional)
                milestone = None
                ms_val = (row.get('milestone') or row.get('milestone_name') or '').strip()
                if ms_val:
                    milestone = Milestone.objects.filter(project=proj, name__iexact=ms_val).first()
                    if not milestone:
                        errors.append(f"Row {row_idx}: Milestone '{ms_val}' not found under project '{proj.project_code}'.")
                        continue

                # Assigned to (optional)
                assigned_to = None
                emp_val = (
                    row.get('assigned_to') or
                    row.get('assignee') or
                    row.get('employee') or
                    row.get('employee_code') or ''
                ).strip()
                if emp_val:
                    assigned_to = Employee.objects.filter(
                        Q(employee_code__iexact=emp_val) |
                        Q(employee_id__iexact=emp_val) |
                        Q(user__username__iexact=emp_val) |
                        Q(user__email__iexact=emp_val)
                    ).first()
                    if not assigned_to:
                        errors.append(f"Row {row_idx}: Employee '{emp_val}' not found.")
                        continue

                # Status
                st_val = (row.get('status') or 'PENDING').strip().upper().replace(' ', '_')
                task_status = st_val if st_val in ['PENDING', 'IN_PROGRESS', 'COMPLETED'] else 'PENDING'

                # Estimated hours
                est_val = row.get('estimated_hours') or row.get('estimate') or row.get('hours') or '0'
                est_hours = parse_decimal_value(est_val, default=0.0)
                if est_hours is None or est_hours < 0:
                    errors.append(f"Row {row_idx}: Invalid estimated hours '{est_val}'.")
                    continue

                # Due date
                due_val = row.get('due_date') or row.get('due') or row.get('deadline')
                parsed_due = parse_date_string(due_val)
                if due_val and not parsed_due:
                    errors.append(f"Row {row_idx}: Invalid due date format '{due_val}'. Use YYYY-MM-DD.")
                    continue

                desc_val = (row.get('description') or row.get('desc') or row.get('details') or '').strip()

                try:
                    task = Task(
                        project=proj,
                        milestone=milestone,
                        title=title,
                        description=desc_val,
                        assigned_to=assigned_to,
                        status=task_status,
                        estimated_hours=est_hours,
                        due_date=parsed_due,
                        created_by=request.user
                    )
                    task.full_clean()
                    task.save()
                    success_count += 1
                except ValidationError as ve:
                    err_text = "; ".join(ve.messages if hasattr(ve, 'messages') else [str(ve)])
                    errors.append(f"Row {row_idx} ('{title}'): {err_text}")
                except Exception as ex:
                    errors.append(f"Row {row_idx} ('{title}'): {str(ex)}")

            if success_count > 0:
                messages.success(request, f"Successfully imported {success_count} task(s).")
            if errors:
                preview = " | ".join(errors[:5])
                more_suffix = f" ...and {len(errors) - 5} more issues." if len(errors) > 5 else ""
                messages.warning(request, f"{len(errors)} row(s) had issues: {preview}{more_suffix}")
            if success_count == 0 and not errors:
                messages.info(request, "No new tasks were imported.")

            return redirect('task_page')
        else:
            messages.error(request, "Please provide a valid CSV or Excel file.")
            return redirect('task_page')

    form = ImportFileForm()
    active_projects = Project.objects.filter(is_archived=False)[:10]
    context = {
        'form': form,
        'active_projects': active_projects,
        'is_modal': is_modal
    }
    template_name = 'tasks/modal_import.html' if is_modal else 'tasks/page_import.html'
    return render(request, template_name, context)


# ------------------------------------------------------------------------------
# TIMESHEET IMPORT & TEMPLATE DOWNLOAD
# ------------------------------------------------------------------------------

@login_required
def timesheet_import_template(request):
    """
    Downloads a sample template (CSV or Excel) for importing timesheets.
    """
    format_type = request.GET.get('format', 'csv').lower()

    headers = [
        'date',
        'project_code',
        'task_title',
        'employee_code',
        'hours',
        'description',
        'billable'
    ]

    sample_proj = Project.objects.filter(is_archived=False).first()
    proj_code = sample_proj.project_code if sample_proj else 'PRJ-001'

    sample_emp = Employee.objects.filter(is_active=True).first()
    emp_code = sample_emp.employee_code if sample_emp else 'EMP-2026-0001'

    sample_task = Task.objects.filter(project=sample_proj).first() if sample_proj else None
    task_name = sample_task.title if sample_task else 'Feature Development'

    today_str = timezone.now().strftime('%Y-%m-%d')
    yesterday_str = (timezone.now() - timedelta(days=1)).strftime('%Y-%m-%d')

    sample_rows = [
        [
            today_str,
            proj_code,
            task_name,
            emp_code,
            '7.50',
            'Implemented API endpoints and database models',
            'Yes'
        ],
        [
            yesterday_str,
            proj_code,
            task_name,
            emp_code,
            '8.00',
            'Frontend component building and unit testing',
            'Yes'
        ]
    ]

    if format_type == 'xlsx':
        import openpyxl
        from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
        from openpyxl.utils import get_column_letter

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Timesheet Template"

        ws.append(headers)
        for row in sample_rows:
            ws.append(row)

        header_font = Font(bold=True, color="FFFFFF", size=11)
        header_fill = PatternFill("solid", fgColor="2A3830")

        for col_idx in range(1, len(headers) + 1):
            cell = ws.cell(row=1, column=col_idx)
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = Alignment(horizontal='center', vertical='center')
            col_letter = get_column_letter(col_idx)
            ws.column_dimensions[col_letter].width = 22

        response = HttpResponse(content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        response['Content-Disposition'] = 'attachment; filename="timesheet_import_template.xlsx"'
        wb.save(response)
        return response

    # CSV by default
    response = HttpResponse(content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = 'attachment; filename="timesheet_import_template.csv"'
    writer = csv.writer(response)
    writer.writerow(headers)
    for row in sample_rows:
        writer.writerow(row)
    return response


@login_required
def timesheet_import(request):
    """
    Handles timesheet entry import via CSV or Excel file upload.
    Supports modal display and full page fallback.
    """
    is_modal = request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.GET.get('modal') == '1'

    is_manager_or_admin = (
        request.user.is_superuser or
        (hasattr(request.user, 'employee') and request.user.employee.role in ['ADMIN', 'MANAGER'])
    )

    if request.method == 'POST':
        form = ImportFileForm(request.POST, request.FILES)
        if form.is_valid():
            uploaded_file = request.FILES['file']
            try:
                rows = parse_tabular_file(uploaded_file)
            except Exception as e:
                messages.error(request, f"Error reading file: {str(e)}")
                return redirect('timesheet_list')

            if not rows:
                messages.warning(request, "The uploaded file contains no data rows.")
                return redirect('timesheet_list')

            success_count = 0
            errors = []

            for row_idx, row in enumerate(rows, start=2): # Header is row 1
                proj_val = (
                    row.get('project_code') or
                    row.get('project') or
                    row.get('project_id') or
                    row.get('project_name') or ''
                ).strip()

                date_val = row.get('date') or row.get('log_date') or row.get('entry_date')
                hours_val = row.get('hours') or row.get('duration') or row.get('logged_hours')
                desc_val = (
                    row.get('description') or
                    row.get('desc') or
                    row.get('work_done') or
                    row.get('notes') or ''
                ).strip()
                billable_val = row.get('billable') or row.get('is_billable')

                if not proj_val:
                    errors.append(f"Row {row_idx}: Project code is required.")
                    continue

                if not desc_val:
                    errors.append(f"Row {row_idx}: Description is required.")
                    continue

                proj = Project.objects.filter(
                    Q(project_code__iexact=proj_val) | Q(name__iexact=proj_val)
                ).first()
                if not proj:
                    errors.append(f"Row {row_idx}: Project '{proj_val}' does not exist.")
                    continue

                # Employee determination
                emp = None
                emp_val = (
                    row.get('employee_code') or
                    row.get('employee') or
                    row.get('emp') or
                    row.get('username') or ''
                ).strip()

                if is_manager_or_admin and emp_val:
                    emp = Employee.objects.filter(
                        Q(employee_code__iexact=emp_val) |
                        Q(employee_id__iexact=emp_val) |
                        Q(user__username__iexact=emp_val) |
                        Q(user__email__iexact=emp_val)
                    ).first()
                    if not emp:
                        errors.append(f"Row {row_idx}: Employee '{emp_val}' not found.")
                        continue
                else:
                    if hasattr(request.user, 'employee'):
                        emp = request.user.employee
                    else:
                        errors.append(f"Row {row_idx}: Current user has no active employee profile.")
                        continue

                # Date parsing
                parsed_date = parse_date_string(date_val) if date_val else timezone.now().date()
                if not parsed_date:
                    errors.append(f"Row {row_idx}: Invalid date format '{date_val}'. Use YYYY-MM-DD.")
                    continue

                # Hours parsing
                hours = parse_decimal_value(hours_val)
                if hours is None or hours <= 0:
                    errors.append(f"Row {row_idx}: Invalid hours value '{hours_val}'. Must be greater than 0.")
                    continue

                # Task (optional)
                task = None
                task_val = (
                    row.get('task_title') or
                    row.get('task') or
                    row.get('task_name') or
                    row.get('title') or ''
                ).strip()
                if task_val:
                    task = Task.objects.filter(project=proj, title__iexact=task_val).first()
                    if not task and task_val.isdigit():
                        task = Task.objects.filter(project=proj, id=int(task_val)).first()

                billable = parse_bool_value(billable_val, default=True)

                try:
                    entry = TimesheetEntry(
                        employee=emp,
                        project=proj,
                        task=task,
                        date=parsed_date,
                        hours=hours,
                        description=desc_val,
                        billable=billable
                    )
                    entry.full_clean()
                    entry.save()
                    success_count += 1
                except ValidationError as ve:
                    err_text = "; ".join(ve.messages if hasattr(ve, 'messages') else [str(ve)])
                    errors.append(f"Row {row_idx}: {err_text}")
                except Exception as ex:
                    errors.append(f"Row {row_idx}: {str(ex)}")

            if success_count > 0:
                messages.success(request, f"Successfully imported {success_count} timesheet entry(ies).")
            if errors:
                preview = " | ".join(errors[:5])
                more_suffix = f" ...and {len(errors) - 5} more issues." if len(errors) > 5 else ""
                messages.warning(request, f"{len(errors)} row(s) had issues: {preview}{more_suffix}")
            if success_count == 0 and not errors:
                messages.info(request, "No timesheet entries were imported.")

            return redirect('timesheet_list')
        else:
            messages.error(request, "Please provide a valid CSV or Excel file.")
            return redirect('timesheet_list')

    form = ImportFileForm()
    active_projects = Project.objects.filter(is_archived=False)[:10]
    context = {
        'form': form,
        'active_projects': active_projects,
        'is_modal': is_modal,
        'is_manager_or_admin': is_manager_or_admin
    }
    template_name = 'timesheet/modal_import.html' if is_modal else 'timesheet/timesheet_import_page.html'
    return render(request, template_name, context)


# ----------------------------------------------------
# Server Credentials & Project Access Management
# ----------------------------------------------------
@login_required
def server_credentials_list(request):
    user = request.user
    emp = getattr(user, 'employee', None)
    is_admin = user.is_superuser or (emp and emp.role in ['ADMIN', 'MANAGER'])

    if is_admin:
        creds = ProjectServerCredential.objects.select_related('project', 'created_by')
        projects = Project.objects.filter(is_archived=False).order_by('name')
    elif emp:
        today = timezone.now().date()
        allocated_project_ids = ProjectAllocation.objects.filter(
            employee=emp,
            end_date__gte=today
        ).values_list('project_id', flat=True)
        creds = ProjectServerCredential.objects.filter(
            project_id__in=allocated_project_ids,
            is_active=True
        ).select_related('project', 'created_by')
        projects = Project.objects.filter(id__in=allocated_project_ids).order_by('name')
    else:
        creds = ProjectServerCredential.objects.none()
        projects = Project.objects.none()

    project_id = request.GET.get('project')
    environment = request.GET.get('environment')
    server_type = request.GET.get('type')
    q = request.GET.get('q')

    if project_id:
        creds = creds.filter(project_id=project_id)
    if environment:
        creds = creds.filter(environment=environment)
    if server_type:
        creds = creds.filter(server_type=server_type)
    if q:
        creds = creds.filter(
            Q(name__icontains=q) |
            Q(host_or_ip__icontains=q) |
            Q(username__icontains=q) |
            Q(project__name__icontains=q) |
            Q(project__project_code__icontains=q)
        )

    context = {
        'credentials': creds,
        'projects': projects,
        'selected_project': project_id,
        'selected_env': environment,
        'selected_type': server_type,
        'search_query': q or '',
        'is_admin': is_admin
    }
    return render(request, 'timesheet/credentials_list.html', context)


@login_required
def project_servers(request, pk):
    project = get_object_or_404(Project, pk=pk)
    user = request.user
    emp = getattr(user, 'employee', None)
    is_admin = user.is_superuser or (emp and emp.role in ['ADMIN', 'MANAGER'])

    if not project.user_can_view_tab(user, 'servers'):
        messages.error(request, "Access restricted. You do not have permission to view server credentials for this project.")
        return redirect('project_tracker', pk=project.pk)

    credentials = project.server_credentials.all().order_by('-environment', 'name')
    tab_perms = project.get_user_tab_permissions(user)
    context = {
        'project': project,
        'credentials': credentials,
        'is_admin': is_admin,
        'tab_perms': tab_perms,
    }
    return render(request, 'timesheet/project_servers.html', context)


@login_required
def server_create(request, project_id=None):
    user = request.user
    emp = getattr(user, 'employee', None)
    is_admin = user.is_superuser or (emp and emp.role in ['ADMIN', 'MANAGER'])

    if not is_admin:
        messages.error(request, "Only Admins and Managers can add server credentials.")
        return redirect('server_credentials_list')

    is_modal = request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.GET.get('modal') == '1'

    if request.method == 'POST':
        form = ProjectServerCredentialForm(request.POST)
        if form.is_valid():
            cred = form.save(commit=False)
            cred.created_by = user
            cred.save()
            messages.success(request, f"Server credential '{cred.name}' saved successfully.")

            if is_modal:
                return JsonResponse({'success': True, 'redirect': reverse('server_credentials_list')})
            return redirect('server_credentials_list')
        else:
            if is_modal:
                html = render_to_string('timesheet/modal_server_form.html', {'form': form, 'project_id': project_id}, request=request)
                return JsonResponse({'html': html}, status=400)
    else:
        initial = {}
        if project_id:
            initial['project'] = project_id
        form = ProjectServerCredentialForm(initial=initial, project_id=project_id)

    context = {
        'form': form,
        'project_id': project_id,
        'is_modal': is_modal
    }
    template = 'timesheet/modal_server_form.html' if is_modal else 'timesheet/server_form_page.html'
    return render(request, template, context)


@login_required
def server_edit(request, pk):
    user = request.user
    emp = getattr(user, 'employee', None)
    is_admin = user.is_superuser or (emp and emp.role in ['ADMIN', 'MANAGER'])

    if not is_admin:
        messages.error(request, "Only Admins and Managers can edit server credentials.")
        return redirect('server_credentials_list')

    cred = get_object_or_404(ProjectServerCredential, pk=pk)
    is_modal = request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.GET.get('modal') == '1'

    if request.method == 'POST':
        form = ProjectServerCredentialForm(request.POST, instance=cred)
        if form.is_valid():
            form.save()
            messages.success(request, f"Server credential '{cred.name}' updated successfully.")
            if is_modal:
                return JsonResponse({'success': True, 'redirect': reverse('server_credentials_list')})
            return redirect('server_credentials_list')
        else:
            if is_modal:
                html = render_to_string('timesheet/modal_server_form.html', {'form': form, 'cred': cred}, request=request)
                return JsonResponse({'html': html}, status=400)
    else:
        form = ProjectServerCredentialForm(instance=cred)

    context = {
        'form': form,
        'cred': cred,
        'is_modal': is_modal
    }
    template = 'timesheet/modal_server_form.html' if is_modal else 'timesheet/server_form_page.html'
    return render(request, template, context)


@login_required
def server_delete(request, pk):
    user = request.user
    emp = getattr(user, 'employee', None)
    if not (user.is_superuser or (emp and emp.role in ['ADMIN', 'MANAGER'])):
        messages.error(request, "Permission denied.")
        return redirect('server_credentials_list')

    cred = get_object_or_404(ProjectServerCredential, pk=pk)
    if request.method == 'POST':
        name = cred.name
        cred.delete()
        messages.success(request, f"Server credential '{name}' was deleted.")
        return redirect('server_credentials_list')

    return render(request, 'timesheet/entry_confirm_delete.html', {'object': cred, 'title': f"Delete Credential '{cred.name}'"})


# ----------------------------------------------------
# Unified Project Detail Page with Named Tabs (SG-01)
# ----------------------------------------------------
@login_required
def project_detail(request, pk):
    project = get_object_or_404(Project, pk=pk)
    user = request.user
    emp = getattr(user, 'employee', None)
    is_admin = user.is_superuser or (emp and emp.role in ['ADMIN', 'MANAGER'])
    today = timezone.now().date()

    tab_perms = project.get_user_tab_permissions(user)
    is_allocated = bool(emp and project.allocations.filter(employee=emp).exists())
    can_access = is_admin or is_allocated or any(tab_perms.values())
    if not can_access:
        messages.error(request, "You do not have access to this project yet. Please request access.")
        return redirect('project_list')

    active_tab = request.GET.get('tab', 'overview').strip().lower()
    valid_tabs = ['overview', 'tasks', 'milestones', 'team', 'documents', 'credentials', 'bugs']
    if active_tab not in valid_tabs:
        active_tab = 'overview'

    # Enforce tab-level permissions
    if active_tab == 'credentials' and not tab_perms.get('servers'):
        messages.warning(request, "You do not have permission to view credentials for this project.")
        active_tab = 'overview'
    elif active_tab == 'bugs' and not tab_perms.get('bugs'):
        active_tab = 'overview'

    tasks = project.tasks.select_related('assigned_to__user', 'milestone').order_by('-id')
    total_tasks = tasks.count()
    completed_tasks = tasks.filter(status='COMPLETED').count()
    tasks_done_pct = int((completed_tasks / total_tasks) * 100) if total_tasks > 0 else 0
    overdue_tasks_qs = tasks.filter(due_date__lt=today).exclude(status='COMPLETED')
    overdue_tasks_count = overdue_tasks_qs.count()

    total_est = float(project.total_estimated_hours or 0)
    total_logged = float(project.total_logged_hours or 0)
    hours_used_pct = min(100, int((total_logged / total_est) * 100)) if total_est > 0 else 0

    milestones = project.milestones.prefetch_related('tasks').order_by('due_date')
    allocations = project.allocations.select_related('employee__user').order_by('-end_date', 'employee__user__first_name')
    documents = project.documents.order_by('-uploaded_at')
    credentials = project.server_credentials.order_by('-environment', 'name') if tab_perms.get('servers') else []
    bugs = project.bugs.select_related('assigned_to__user', 'reported_by').order_by('-created_at') if tab_perms.get('bugs') else []
    open_bugs_count = project.bugs.exclude(status__in=['CLOSED', 'WONT_FIX']).count() if tab_perms.get('bugs') else 0

    STAGES = [
        {'id': 'REQUIREMENT_ANALYSIS', 'step': 1, 'label': 'Requirement Analysis', 'icon': 'fa-clipboard-list'},
        {'id': 'DEVELOPMENT', 'step': 2, 'label': 'Development', 'icon': 'fa-code'},
        {'id': 'TESTING', 'step': 3, 'label': 'Testing & QA', 'icon': 'fa-flask'},
        {'id': 'DEPLOYMENT', 'step': 4, 'label': 'Deployment', 'icon': 'fa-rocket'},
        {'id': 'COMPLETED', 'step': 5, 'label': 'Completed', 'icon': 'fa-circle-check'},
    ]
    current_step = project.stage_step
    stages_data = []
    for s in STAGES:
        sc = dict(s)
        sc['state'] = 'completed' if s['step'] < current_step else ('current' if s['step'] == current_step else 'upcoming')
        stages_data.append(sc)

    context = {
        'project': project,
        'active_tab': active_tab,
        'tab_perms': tab_perms,
        'is_admin': is_admin,
        'today': today,
        'stages': stages_data,
        'current_step': current_step,
        'tasks': tasks,
        'recent_tasks': tasks[:6],
        'total_tasks': total_tasks,
        'completed_tasks': completed_tasks,
        'tasks_done_pct': tasks_done_pct,
        'overdue_tasks_count': overdue_tasks_count,
        'total_est': total_est,
        'total_logged': total_logged,
        'hours_used_pct': hours_used_pct,
        'milestones': milestones,
        'allocations': allocations,
        'documents': documents,
        'credentials': credentials,
        'bugs': bugs,
        'open_bugs_count': open_bugs_count,
        'active_servers_count': project.active_servers_count,
    }
    return render(request, 'timesheet/project_detail.html', context)


# ----------------------------------------------------
# Project Software Lifecycle Visual Progress Tracker
# ----------------------------------------------------
@login_required
def project_tracker(request, pk):
    project = get_object_or_404(Project, pk=pk)
    user = request.user
    emp = getattr(user, 'employee', None)
    is_admin = user.is_superuser or (emp and emp.role in ['ADMIN', 'MANAGER'])

    if not project.user_can_view_tab(user, 'tracker'):
        messages.error(request, "Access restricted. You do not have permission to view the progress tracker for this project.")
        return redirect('project_list')

    # 5 Software Lifecycle Pipeline Stages
    STAGES = [
        {
            'id': 'REQUIREMENT_ANALYSIS',
            'step': 1,
            'label': 'Requirement Analysis',
            'short_desc': 'Scope, documentation & client specs',
            'icon': 'fa-clipboard-list'
        },
        {
            'id': 'DEVELOPMENT',
            'step': 2,
            'label': 'Development',
            'short_desc': 'Sprint coding, features & milestones',
            'icon': 'fa-code'
        },
        {
            'id': 'TESTING',
            'step': 3,
            'label': 'Testing & QA',
            'short_desc': 'Unit testing, QA verification & bugs',
            'icon': 'fa-flask'
        },
        {
            'id': 'DEPLOYMENT',
            'step': 4,
            'label': 'Deployment',
            'short_desc': 'Server setup, staging & production release',
            'icon': 'fa-rocket'
        },
        {
            'id': 'COMPLETED',
            'step': 5,
            'label': 'Completed / Delivered',
            'short_desc': 'Client signoff & project delivered',
            'icon': 'fa-circle-check'
        }
    ]

    current_step = project.stage_step

    stages_data = []
    for s in STAGES:
        if s['step'] < current_step:
            state = 'completed'
        elif s['step'] == current_step:
            state = 'current'
        else:
            state = 'upcoming'
        s_copy = dict(s)
        s_copy['state'] = state
        stages_data.append(s_copy)

    milestones = project.milestones.prefetch_related('tasks').order_by('due_date')
    tasks = project.tasks.select_related('assigned_to__user', 'milestone').order_by('-id')

    total_est = project.total_estimated_hours
    total_logged = project.total_logged_hours
    remaining_hrs = project.remaining_hours

    logged_days = project.timesheets.values('date').distinct().count()
    if logged_days > 0 and total_logged > 0:
        avg_daily = float(total_logged) / float(logged_days)
        est_days_needed = int(remaining_hrs / avg_daily) if avg_daily > 0 else 0
        projected_date = timezone.now().date() + timedelta(days=est_days_needed)
    else:
        projected_date = project.end_date

    servers = project.server_credentials.filter(is_active=True).order_by('-environment')
    tab_perms = project.get_user_tab_permissions(user)

    context = {
        'project': project,
        'stages': stages_data,
        'current_step': current_step,
        'milestones': milestones,
        'tasks': tasks,
        'total_est': total_est,
        'total_logged': total_logged,
        'remaining_hrs': remaining_hrs,
        'projected_date': projected_date,
        'servers': servers,
        'is_admin': is_admin,
        'tab_perms': tab_perms,
    }
    return render(request, 'timesheet/project_tracker.html', context)


@login_required
def project_update_stage(request, pk):
    project = get_object_or_404(Project, pk=pk)
    user = request.user
    emp = getattr(user, 'employee', None)
    is_admin = user.is_superuser or (emp and emp.role in ['ADMIN', 'MANAGER'])

    if not is_admin:
        return JsonResponse({'success': False, 'error': 'Permission denied.'}, status=403)

    if request.method == 'POST':
        new_status = request.POST.get('status')
        valid_statuses = [choice[0] for choice in Project.STATUS_CHOICES]
        if new_status in valid_statuses:
            project.status = new_status
            project.save()
            messages.success(request, f"Project status moved to '{project.get_status_display()}'.")
            if request.headers.get('x-requested-with') == 'XMLHttpRequest':
                return JsonResponse({'success': True, 'new_status': new_status, 'status_display': project.get_status_display()})
            return redirect('project_tracker', pk=project.pk)
        else:
            return JsonResponse({'success': False, 'error': 'Invalid status.'}, status=400)

    return redirect('project_tracker', pk=project.pk)


# ----------------------------------------------------
# Project DevOps Runbook & Workspace
# ----------------------------------------------------
@login_required
def project_devops(request, pk):
    project = get_object_or_404(Project, pk=pk)
    user = request.user
    emp = getattr(user, 'employee', None)
    is_admin = user.is_superuser or (emp and emp.role in ['ADMIN', 'MANAGER'])

    # Check permission
    if not project.user_can_view_tab(user, 'devops'):
        messages.error(request, "Access restricted. You do not have permission to view the DevOps Runbook for this project.")
        return redirect('project_tracker', pk=project.pk)

    runbook, _ = ProjectDevOpsRunbook.objects.get_or_create(project=project)

    # Parse pip requirements into a clean list of chips
    pip_items = []
    if runbook.pip_requirements:
        raw_pips = re.split(r'[\r\n,]+', runbook.pip_requirements)
        pip_items = [p.strip() for p in raw_pips if p.strip()]

    # Parse deployment commands into lines for clean code presentation
    deploy_lines = []
    if runbook.deployment_commands:
        deploy_lines = [line.strip() for line in runbook.deployment_commands.splitlines() if line.strip()]

    # Parse env variables into lines
    env_lines = []
    if runbook.env_variables:
        env_lines = [line.strip() for line in runbook.env_variables.splitlines() if line.strip()]

    tab_perms = project.get_user_tab_permissions(user)

    context = {
        'project': project,
        'runbook': runbook,
        'pip_items': pip_items,
        'deploy_lines': deploy_lines,
        'env_lines': env_lines,
        'is_admin': is_admin,
        'tab_perms': tab_perms,
    }
    return render(request, 'timesheet/project_devops.html', context)


@login_required
def project_devops_edit(request, pk):
    project = get_object_or_404(Project, pk=pk)
    user = request.user
    emp = getattr(user, 'employee', None)
    is_admin = user.is_superuser or (emp and emp.role in ['ADMIN', 'MANAGER'])

    if not is_admin:
        messages.error(request, "Only Admins and Managers can edit the DevOps Runbook.")
        return redirect('project_devops', pk=project.pk)

    runbook, _ = ProjectDevOpsRunbook.objects.get_or_create(project=project)
    is_modal = request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.GET.get('modal') == '1'

    if request.method == 'POST':
        form = ProjectDevOpsRunbookForm(request.POST, instance=runbook)
        if form.is_valid():
            obj = form.save(commit=False)
            obj.project = project
            obj.updated_by = user
            obj.save()
            messages.success(request, f"DevOps Runbook for {project.name} updated successfully.")
            if is_modal:
                return JsonResponse({'success': True, 'redirect': reverse('project_devops', kwargs={'pk': project.pk})})
            return redirect('project_devops', pk=project.pk)
        else:
            if is_modal:
                from django.template.loader import render_to_string
                html = render_to_string('timesheet/modal_devops_form.html', {'form': form, 'project': project}, request=request)
                return JsonResponse({'html': html}, status=400)
    else:
        form = ProjectDevOpsRunbookForm(instance=runbook)

    context = {
        'project': project,
        'form': form,
        'is_modal': is_modal,
    }
    template = 'timesheet/modal_devops_form.html' if is_modal else 'timesheet/project_devops_form.html'
    return render(request, template, context)


# ----------------------------------------------------
# Granular Tab View Permissions Management
# ----------------------------------------------------
@login_required
def project_tab_permissions(request, pk):
    project = get_object_or_404(Project, pk=pk)
    user = request.user
    emp = getattr(user, 'employee', None)
    is_admin = user.is_superuser or (emp and emp.role in ['ADMIN', 'MANAGER'])

    if not is_admin:
        messages.error(request, "Only Admins and Managers can manage project tab permissions.")
        return redirect('project_tracker', pk=project.pk)

    # Get all active employees allocated to this project
    allocations = project.allocations.filter(employee__is_active=True).select_related('employee__user')
    allocated_employees = [a.employee for a in allocations]

    # Also retrieve any other employees who might already have a custom record
    existing_perms = {p.employee_id: p for p in project.tab_permissions.select_related('employee__user').all()}

    # Merge list of employees to manage
    all_employees = list(allocated_employees)
    for p in existing_perms.values():
        if p.employee not in all_employees:
            all_employees.append(p.employee)

    # If no employees allocated, also include active employees from system so admin can configure ahead
    if not all_employees:
        all_employees = list(Employee.objects.filter(is_active=True).select_related('user'))

    # Build data list for template
    employee_perms_data = []
    for emp_obj in all_employees:
        perm = existing_perms.get(emp_obj.pk)
        is_alloc = emp_obj in allocated_employees
        if not perm:
            perm_dict = {
                'employee': emp_obj,
                'can_view_tracker': True if is_alloc else False,
                'can_view_servers': False,
                'can_view_milestones': True if is_alloc else False,
                'can_view_documents': True if is_alloc else False,
                'can_view_devops': False,
                'can_view_bugs': True if is_alloc else False,
                'is_allocated': is_alloc,
                'is_persisted': False,
            }
        else:
            perm_dict = {
                'employee': emp_obj,
                'can_view_tracker': perm.can_view_tracker,
                'can_view_servers': perm.can_view_servers,
                'can_view_milestones': perm.can_view_milestones,
                'can_view_documents': perm.can_view_documents,
                'can_view_devops': perm.can_view_devops,
                'can_view_bugs': perm.can_view_bugs,
                'is_allocated': is_alloc,
                'is_persisted': True,
            }
        employee_perms_data.append(perm_dict)

    if request.method == 'POST':
        # Batch save all submitted checkboxes
        for emp_obj in all_employees:
            prefix = f"emp_{emp_obj.pk}_"
            can_tracker = f"{prefix}tracker" in request.POST
            can_servers = f"{prefix}servers" in request.POST
            can_milestones = f"{prefix}milestones" in request.POST
            can_documents = f"{prefix}documents" in request.POST
            can_devops = f"{prefix}devops" in request.POST
            can_bugs = f"{prefix}bugs" in request.POST

            ProjectTabPermission.objects.update_or_create(
                project=project,
                employee=emp_obj,
                defaults={
                    'can_view_tracker': can_tracker,
                    'can_view_servers': can_servers,
                    'can_view_milestones': can_milestones,
                    'can_view_documents': can_documents,
                    'can_view_devops': can_devops,
                    'can_view_bugs': can_bugs,
                }
            )

        messages.success(request, f"Tab view permissions for {project.name} updated successfully.")
        return redirect('project_tab_permissions', pk=project.pk)

    tab_perms = project.get_user_tab_permissions(user)

    context = {
        'project': project,
        'employee_perms_data': employee_perms_data,
        'tab_perms': tab_perms,
        'is_admin': is_admin,
    }
    return render(request, 'timesheet/project_tab_permissions.html', context)


@login_required
def project_tab_permissions_toggle(request, pk, employee_id):
    project = get_object_or_404(Project, pk=pk)
    user = request.user
    emp = getattr(user, 'employee', None)
    is_admin = user.is_superuser or (emp and emp.role in ['ADMIN', 'MANAGER'])

    if not is_admin:
        return JsonResponse({'success': False, 'error': 'Permission denied.'}, status=403)

    if request.method == 'POST':
        target_employee = get_object_or_404(Employee, pk=employee_id)
        action = request.POST.get('action', 'toggle')

        perm, _ = ProjectTabPermission.objects.get_or_create(
            project=project,
            employee=target_employee,
            defaults={
                'can_view_tracker': True,
                'can_view_servers': False,
                'can_view_milestones': True,
                'can_view_documents': True,
                'can_view_devops': False,
                'can_view_bugs': True,
            }
        )

        if action == 'toggle':
            field = request.POST.get('field')
            if field in ['can_view_tracker', 'can_view_servers', 'can_view_milestones', 'can_view_documents', 'can_view_devops', 'can_view_bugs']:
                val = request.POST.get('value')
                new_val = not getattr(perm, field) if val is None else (val in ['true', '1', True])
                setattr(perm, field, new_val)
                perm.save()
                return JsonResponse({'success': True, 'field': field, 'new_value': new_val})

        elif action == 'preset':
            preset = request.POST.get('preset')
            if preset in ['full', 'devops']:
                perm.can_view_tracker = True
                perm.can_view_servers = True
                perm.can_view_milestones = True
                perm.can_view_documents = True
                perm.can_view_devops = True
                perm.can_view_bugs = True
            elif preset == 'developer':
                perm.can_view_tracker = True
                perm.can_view_servers = True
                perm.can_view_milestones = True
                perm.can_view_documents = True
                perm.can_view_devops = False
                perm.can_view_bugs = True
            elif preset == 'viewer':
                perm.can_view_tracker = True
                perm.can_view_servers = False
                perm.can_view_milestones = True
                perm.can_view_documents = True
                perm.can_view_devops = False
                perm.can_view_bugs = True
            elif preset == 'none':
                perm.can_view_tracker = False
                perm.can_view_servers = False
                perm.can_view_milestones = False
                perm.can_view_documents = False
                perm.can_view_devops = False
                perm.can_view_bugs = False
            perm.save()
            return JsonResponse({
                'success': True,
                'perms': {
                    'tracker': perm.can_view_tracker,
                    'servers': perm.can_view_servers,
                    'milestones': perm.can_view_milestones,
                    'documents': perm.can_view_documents,
                    'devops': perm.can_view_devops,
                    'bugs': perm.can_view_bugs,
                }
            })

    return JsonResponse({'success': False, 'error': 'Invalid request.'}, status=400)


# ----------------------------------------------------
# Bug Tracker Module (Inspired by uBugTrack)
# ----------------------------------------------------

def _is_bug_manager(user):
    emp = getattr(user, 'employee', None)
    return user.is_superuser or (emp and emp.role in ['ADMIN', 'MANAGER', 'TESTER'])


def _bug_stats_for_qs(qs):
    return {
        'total': qs.count(),
        'open': qs.filter(status__in=['OPEN', 'ASSIGNED', 'REOPENED']).count(),
        'in_progress': qs.filter(status='IN_PROGRESS').count(),
        'fixed': qs.filter(status='FIXED').count(),
        'critical': qs.filter(severity__in=['CRITICAL', 'HIGH']).exclude(status__in=['CLOSED', 'WONT_FIX']).count(),
        'closed': qs.filter(status__in=['CLOSED', 'WONT_FIX']).count(),
    }


def _apply_bug_filters(qs, request):
    project_id = request.GET.get('project', '').strip()
    status = request.GET.get('status', '').strip()
    severity = request.GET.get('severity', '').strip()
    priority = request.GET.get('priority', '').strip()
    assigned_to = request.GET.get('assigned_to', '').strip()
    tab = request.GET.get('tab', 'all').strip()
    q = request.GET.get('q', '').strip()

    user = request.user
    emp = getattr(user, 'employee', None)

    if tab == 'assigned_to_me' and emp:
        qs = qs.filter(assigned_to=emp)
    elif tab == 'reported_by_me':
        qs = qs.filter(reported_by=user)
    elif tab == 'open':
        qs = qs.exclude(status__in=['CLOSED', 'WONT_FIX'])
    elif tab == 'retest':
        qs = qs.filter(status='FIXED')
    elif tab == 'critical':
        qs = qs.filter(severity__in=['CRITICAL', 'HIGH']).exclude(status__in=['CLOSED', 'WONT_FIX'])

    if project_id:
        qs = qs.filter(project_id=project_id)
    if status:
        qs = qs.filter(status=status)
    if severity:
        qs = qs.filter(severity=severity)
    if priority:
        qs = qs.filter(priority=priority)
    if assigned_to == 'unassigned':
        qs = qs.filter(assigned_to__isnull=True)
    elif assigned_to:
        qs = qs.filter(assigned_to_id=assigned_to)
    if q:
        qs = qs.filter(
            Q(bug_key__icontains=q) |
            Q(title__icontains=q) |
            Q(description__icontains=q) |
            Q(module_or_page__icontains=q) |
            Q(project__name__icontains=q) |
            Q(project__project_code__icontains=q)
        )

    filters = {
        'project': project_id,
        'status': status,
        'severity': severity,
        'priority': priority,
        'assigned_to': assigned_to,
        'tab': tab,
        'q': q,
    }
    return qs, filters


@login_required
def bug_list(request):
    user = request.user
    emp = getattr(user, 'employee', None)
    is_admin = user.is_superuser or (emp and emp.role in ['ADMIN', 'MANAGER'])
    is_tester = emp and emp.role == 'TESTER'

    base_qs = Bug.objects.select_related(
        'project', 'milestone', 'task', 'reported_by', 'assigned_to__user'
    ).prefetch_related('attachments', 'comments')

    if _is_bug_manager(user):
        projects = Project.objects.filter(is_archived=False).order_by('-start_date', 'name')
    elif emp:
        allocated_project_ids = ProjectAllocation.objects.filter(
            employee=emp
        ).values_list('project_id', flat=True)
        base_qs = base_qs.filter(
            Q(project_id__in=allocated_project_ids) |
            Q(assigned_to=emp) |
            Q(reported_by=user)
        ).distinct()
        projects = Project.objects.filter(
            Q(id__in=allocated_project_ids) | Q(bugs__assigned_to=emp) | Q(bugs__reported_by=user),
            is_archived=False
        ).distinct().order_by('-start_date', 'name')
    else:
        base_qs = base_qs.filter(reported_by=user)
        projects = Project.objects.filter(is_archived=False).order_by('-start_date', 'name')

    stats = _bug_stats_for_qs(base_qs)
    bugs, filters = _apply_bug_filters(base_qs, request)
    employees = Employee.objects.filter(is_active=True).select_related('user').order_by('user__first_name', 'user__username')

    context = {
        'bugs': bugs,
        'stats': stats,
        'filters': filters,
        'projects': projects,
        'employees': employees,
        'status_choices': Bug.STATUS_CHOICES,
        'severity_choices': Bug.SEVERITY_CHOICES,
        'priority_choices': Bug.PRIORITY_CHOICES,
        'is_admin': is_admin,
        'is_tester': is_tester,
        'can_report_bug': True,
    }
    return render(request, 'timesheet/bug_list.html', context)


@login_required
def project_bugs(request, pk):
    project = get_object_or_404(Project, pk=pk)
    user = request.user
    emp = getattr(user, 'employee', None)
    is_admin = user.is_superuser or (emp and emp.role in ['ADMIN', 'MANAGER'])

    if not project.user_can_view_tab(user, 'bugs'):
        messages.error(request, "Access restricted. You do not have permission to view bugs for this project.")
        return redirect('project_tracker', pk=project.pk)

    base_qs = project.bugs.select_related(
        'project', 'milestone', 'task', 'reported_by', 'assigned_to__user'
    ).prefetch_related('attachments', 'comments')

    stats = _bug_stats_for_qs(base_qs)
    bugs, filters = _apply_bug_filters(base_qs, request)
    employees = Employee.objects.filter(is_active=True).select_related('user').order_by('user__first_name', 'user__username')
    tab_perms = project.get_user_tab_permissions(user)

    context = {
        'project': project,
        'bugs': bugs,
        'stats': stats,
        'filters': filters,
        'employees': employees,
        'status_choices': Bug.STATUS_CHOICES,
        'severity_choices': Bug.SEVERITY_CHOICES,
        'priority_choices': Bug.PRIORITY_CHOICES,
        'is_admin': is_admin,
        'tab_perms': tab_perms,
    }
    return render(request, 'timesheet/project_bugs.html', context)


@login_required
def bug_create(request, project_id=None):
    from django.template.loader import render_to_string

    is_modal = request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.GET.get('modal') == '1'
    project_obj = Project.objects.filter(pk=project_id).first() if project_id else None

    if request.method == 'POST':
        form = BugForm(request.POST, request.FILES, project_id=project_id)
        if form.is_valid():
            bug = form.save(commit=False)
            bug.reported_by = request.user
            bug.save()

            files = request.FILES.getlist('attachments')
            for f in files:
                BugAttachment.objects.create(
                    bug=bug,
                    file=f,
                    caption=f.name,
                    uploaded_by=request.user
                )

            if bug.assigned_to:
                assignee_name = bug.assigned_to.user.get_full_name() or bug.assigned_to.user.username
                BugComment.objects.create(
                    bug=bug,
                    author=request.user,
                    comment=f"Bug reported and assigned to {assignee_name}.",
                    is_status_change=True
                )
            else:
                BugComment.objects.create(
                    bug=bug,
                    author=request.user,
                    comment="Bug reported (Unassigned).",
                    is_status_change=True
                )

            messages.success(request, f"Bug {bug.bug_key} reported successfully.")
            redirect_url = reverse('project_bugs', kwargs={'pk': project_id}) if project_id else reverse('bug_detail', kwargs={'pk': bug.pk})

            if is_modal:
                return JsonResponse({'success': True, 'redirect': redirect_url})
            return redirect(redirect_url)
        else:
            if is_modal:
                html = render_to_string(
                    'timesheet/modal_bug_form.html',
                    {'form': form, 'project': project_obj, 'project_id': project_id, 'is_edit': False},
                    request=request
                )
                return JsonResponse({'html': html}, status=400)
    else:
        initial = {}
        if project_id:
            initial['project'] = project_id
        form = BugForm(initial=initial, project_id=project_id)

    context = {
        'form': form,
        'project': project_obj,
        'project_id': project_id,
        'is_modal': is_modal,
        'is_edit': False,
    }
    template = 'timesheet/modal_bug_form.html' if is_modal else 'timesheet/bug_form_page.html'
    return render(request, template, context)


@login_required
def bug_detail(request, pk):
    bug = get_object_or_404(
        Bug.objects.select_related('project', 'milestone', 'task', 'reported_by', 'assigned_to__user'),
        pk=pk
    )
    user = request.user
    emp = getattr(user, 'employee', None)
    is_admin = user.is_superuser or (emp and emp.role in ['ADMIN', 'MANAGER'])
    can_delete = is_admin or (bug.reported_by_id == user.id)

    if request.method == 'POST' and 'attachment_upload' in request.POST:
        files = request.FILES.getlist('attachments')
        caption = request.POST.get('caption', '').strip()
        for f in files:
            BugAttachment.objects.create(
                bug=bug,
                file=f,
                caption=caption or f.name,
                uploaded_by=user
            )
        if files:
            messages.success(request, f"Uploaded {len(files)} attachment(s).")
        return redirect('bug_detail', pk=bug.pk)

    employees = Employee.objects.filter(is_active=True).select_related('user').order_by('user__first_name', 'user__username')
    comment_form = BugCommentForm()
    tab_perms = bug.project.get_user_tab_permissions(user)

    context = {
        'bug': bug,
        'project': bug.project,
        'attachments': bug.attachments.all(),
        'comments': bug.comments.select_related('author').all(),
        'comment_form': comment_form,
        'employees': employees,
        'status_choices': Bug.STATUS_CHOICES,
        'severity_choices': Bug.SEVERITY_CHOICES,
        'priority_choices': Bug.PRIORITY_CHOICES,
        'is_admin': is_admin,
        'can_delete': can_delete,
        'tab_perms': tab_perms,
    }
    return render(request, 'timesheet/bug_detail.html', context)


@login_required
def bug_edit(request, pk):
    from django.template.loader import render_to_string

    bug = get_object_or_404(Bug, pk=pk)
    is_modal = request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.GET.get('modal') == '1'

    old_status = bug.status
    old_assignee_id = bug.assigned_to_id

    if request.method == 'POST':
        form = BugForm(request.POST, request.FILES, instance=bug)
        if form.is_valid():
            updated_bug = form.save()

            files = request.FILES.getlist('attachments')
            for f in files:
                BugAttachment.objects.create(
                    bug=updated_bug,
                    file=f,
                    caption=f.name,
                    uploaded_by=request.user
                )

            changes = []
            if updated_bug.status != old_status:
                old_label = dict(Bug.STATUS_CHOICES).get(old_status, old_status)
                new_label = updated_bug.get_status_display()
                changes.append(f"Status changed from {old_label} to {new_label}")
            if updated_bug.assigned_to_id != old_assignee_id:
                new_assignee = (
                    updated_bug.assigned_to.user.get_full_name() or updated_bug.assigned_to.user.username
                    if updated_bug.assigned_to else "Unassigned"
                )
                changes.append(f"Assigned to {new_assignee}")
            if changes:
                BugComment.objects.create(
                    bug=updated_bug,
                    author=request.user,
                    comment="; ".join(changes) + ".",
                    is_status_change=True
                )

            messages.success(request, f"Bug {updated_bug.bug_key} updated successfully.")
            redirect_url = reverse('bug_detail', kwargs={'pk': updated_bug.pk})
            if is_modal:
                return JsonResponse({'success': True, 'redirect': redirect_url})
            return redirect(redirect_url)
        else:
            if is_modal:
                html = render_to_string(
                    'timesheet/modal_bug_form.html',
                    {'form': form, 'bug': bug, 'project': bug.project, 'is_edit': True},
                    request=request
                )
                return JsonResponse({'html': html}, status=400)
    else:
        form = BugForm(instance=bug)

    context = {
        'form': form,
        'bug': bug,
        'project': bug.project,
        'is_modal': is_modal,
        'is_edit': True,
    }
    template = 'timesheet/modal_bug_form.html' if is_modal else 'timesheet/bug_form_page.html'
    return render(request, template, context)


@login_required
def bug_delete(request, pk):
    bug = get_object_or_404(Bug, pk=pk)
    user = request.user
    emp = getattr(user, 'employee', None)
    is_admin = user.is_superuser or (emp and emp.role in ['ADMIN', 'MANAGER'])

    if not (is_admin or bug.reported_by_id == user.id):
        messages.error(request, "You do not have permission to delete this bug.")
        return redirect('bug_detail', pk=bug.pk)

    if request.method == 'POST':
        key = bug.bug_key
        project_id = bug.project_id
        bug.delete()
        messages.success(request, f"Bug {key} was deleted.")
        next_url = request.POST.get('next')
        if next_url:
            return redirect(next_url)
        return redirect('project_bugs', pk=project_id)

    return render(request, 'timesheet/entry_confirm_delete.html', {
        'object': bug,
        'title': f"Delete Bug {bug.bug_key}"
    })


@login_required
def bug_quick_update(request, pk):
    bug = get_object_or_404(Bug, pk=pk)
    if request.method != 'POST':
        return redirect('bug_detail', pk=bug.pk)

    old_status = bug.status
    old_assignee_id = bug.assigned_to_id
    changes = []

    new_status = request.POST.get('status')
    if new_status and new_status in dict(Bug.STATUS_CHOICES):
        bug.status = new_status

    if 'assigned_to' in request.POST:
        raw_assignee = request.POST.get('assigned_to', '').strip()
        if raw_assignee == '':
            bug.assigned_to = None
        else:
            assignee = Employee.objects.filter(pk=raw_assignee, is_active=True).first()
            if assignee:
                bug.assigned_to = assignee

    bug.save()

    if bug.status != old_status:
        old_label = dict(Bug.STATUS_CHOICES).get(old_status, old_status)
        changes.append(f"Status changed from {old_label} to {bug.get_status_display()}")
    if bug.assigned_to_id != old_assignee_id:
        new_assignee_name = (
            bug.assigned_to.user.get_full_name() or bug.assigned_to.user.username
            if bug.assigned_to else "Unassigned"
        )
        changes.append(f"Reassigned to {new_assignee_name}")

    if changes:
        BugComment.objects.create(
            bug=bug,
            author=request.user,
            comment="; ".join(changes) + ".",
            is_status_change=True
        )

    if request.headers.get('x-requested-with') == 'XMLHttpRequest':
        return JsonResponse({
            'success': True,
            'status': bug.status,
            'status_display': bug.get_status_display(),
            'assigned_to': (
                bug.assigned_to.user.get_full_name() or bug.assigned_to.user.username
                if bug.assigned_to else "Unassigned"
            )
        })

    messages.success(request, f"Bug {bug.bug_key} updated.")
    return redirect(request.POST.get('next') or reverse('bug_detail', kwargs={'pk': bug.pk}))


@login_required
def bug_add_comment(request, pk):
    bug = get_object_or_404(Bug, pk=pk)
    if request.method == 'POST':
        form = BugCommentForm(request.POST)
        if form.is_valid():
            comment = form.save(commit=False)
            comment.bug = bug
            comment.author = request.user
            comment.save()
            messages.success(request, "Comment added.")
    return redirect('bug_detail', pk=bug.pk)


@login_required
def bug_delete_attachment(request, pk):
    attachment = get_object_or_404(BugAttachment, pk=pk)
    bug = attachment.bug
    user = request.user
    emp = getattr(user, 'employee', None)
    is_admin = user.is_superuser or (emp and emp.role in ['ADMIN', 'MANAGER'])

    if not (is_admin or attachment.uploaded_by_id == user.id or bug.reported_by_id == user.id):
        messages.error(request, "Permission denied.")
        return redirect('bug_detail', pk=bug.pk)

    if request.method == 'POST':
        attachment.delete()
        messages.success(request, "Attachment removed.")
    return redirect('bug_detail', pk=bug.pk)


