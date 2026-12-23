from django import forms
from django.db import models
from django.core.exceptions import ValidationError
from django.contrib.auth.models import User
from django.contrib.auth.forms import UserCreationForm
from .models import *

class RegistrationForm(UserCreationForm):
    # first_name = forms.CharField(max_length=30, required=True)
    # last_name = forms.CharField(max_length=30, required=True)
    email = forms.EmailField(required=True)

    class Meta(UserCreationForm.Meta):
        model = User
        fields = UserCreationForm.Meta.fields + ('email',)

class ProjectForm(forms.ModelForm):
    
    class Meta:
        model = Project
        fields = ['name', 'project_code', 'status', 'description', 'start_date', 'end_date']
        widgets = {
            'start_date': forms.DateInput(attrs={'type': 'date'}),
            'end_date': forms.DateInput(attrs={'type': 'date'}),
            'description': forms.Textarea(attrs={'rows': 3}),
        }

    def clean(self):
        cleaned_data = super().clean()
        instance = Project(**cleaned_data)
        try:
            instance.clean()
        except ValidationError as e:
            raise forms.ValidationError(e.messages)
        return cleaned_data

class AllocationForm(forms.ModelForm):
    class Meta:
        model = ProjectAllocation
        fields = ['employee', 'project', 'allocation_percentage', 'role_in_project', 'start_date', 'end_date']
        widgets = {
            'allocation_percentage': forms.NumberInput(attrs={'min': 1, 'max': 100, 'step': '0.01', 'placeholder': 'e.g. 50 or 100'}),
            'start_date': forms.DateInput(attrs={'type': 'date', 'min': '2000-01-01', 'max': '2099-12-31'}),
            'end_date': forms.DateInput(attrs={'type': 'date', 'min': '2000-01-01', 'max': '2099-12-31'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Only allow approved, active employees (include current instance employee when editing)
        emp_qs = Employee.objects.filter(status='APPROVED', is_active=True).select_related('user').order_by('user__first_name', 'user__username')
        if self.instance.pk and self.instance.employee_id:
            emp_qs = Employee.objects.filter(
                models.Q(status='APPROVED', is_active=True) | models.Q(pk=self.instance.employee_id)
            ).select_related('user').order_by('user__first_name', 'user__username')
        self.fields['employee'].queryset = emp_qs
        self.fields['allocation_percentage'].required = True
        if not self.instance.pk and not self.initial.get('allocation_percentage'):
            self.fields['allocation_percentage'].initial = 100

        # Only allow allocating to non-archived projects
        self.fields['project'].queryset = Project.objects.filter(is_archived=False)
        if self.instance.pk and self.instance.project.is_archived:
            # If editing an existing allocation for an archived project, include it in the queryset
            self.fields['project'].queryset = Project.objects.filter(
                models.Q(is_archived=False) | models.Q(pk=self.instance.project.pk))

    def clean(self):
        cleaned_data = super().clean()
        if not self.errors:
            instance = ProjectAllocation(**cleaned_data)
            try:
                instance.clean()
            except ValidationError as e:
                raise forms.ValidationError(e.messages)
        return cleaned_data

class ProjectAllocationRequestForm(forms.ModelForm):
    class Meta:
        model = ProjectAllocationRequest
        fields = ['project', 'reason']
        widgets = {
            'reason': forms.Textarea(attrs={
                'rows': 3,
                'placeholder': 'Provide a brief reason or details about tasks you need to log (e.g. Assigned to frontend authentication)...',
            }),
        }

    def __init__(self, *args, **kwargs):
        self.employee = kwargs.pop('employee', None)
        super().__init__(*args, **kwargs)
        if self.employee:
            # Exclude projects the employee is already allocated to
            allocated_ids = ProjectAllocation.objects.filter(
                employee=self.employee
            ).values_list('project_id', flat=True)
            self.fields['project'].queryset = Project.objects.filter(
                is_archived=False
            ).exclude(id__in=allocated_ids)
        else:
            self.fields['project'].queryset = Project.objects.filter(is_archived=False)

    def clean(self):
        cleaned_data = super().clean()
        project = cleaned_data.get('project')
        if self.employee and project:
            # Check if pending request already exists
            existing = ProjectAllocationRequest.objects.filter(
                employee=self.employee,
                project=project,
                status='PENDING'
            ).exists()
            if existing:
                raise forms.ValidationError("You already have a pending allocation request for this project.")
        return cleaned_data

# class TimesheetEntryForm(forms.ModelForm):
#     class Meta:
#         model = TimesheetEntry
#         fields = ['project', 'task', 'date', 'hours', 'description', 'billable']
#         widgets = {
#             'date': forms.DateInput(attrs={'type': 'date'}),
#             'description': forms.Textarea(attrs={'rows': 3}),
#         }

#     def __init__(self, *args, **kwargs):
#         self.employee = kwargs.pop('employee', None)
#         super().__init__(*args, **kwargs)
#         if self.employee:
#             # Filter projects to only those where the employee is allocated AND project is not archived
#             allocated_projects = ProjectAllocation.objects.filter(
#                 employee=self.employee
#             ).values_list('project_id', flat=True)
#             self.fields['project'].queryset = Project.objects.filter(id__in=allocated_projects, is_archived=False)

#     def clean(self):
#         cleaned_data = super().clean()
#         if self.employee and not self.errors:
#             # We need to set the employee on the instance before calling clean
#             self.instance.employee = self.employee
#             self.instance.project = cleaned_data.get('project')
#             self.instance.date = cleaned_data.get('date')
#             try:
#                 self.instance.clean()
#             except ValidationError as e:
#                 raise forms.ValidationError(e.messages)
#         return cleaned_data
# class TimesheetEntryForm(forms.ModelForm):
#     class Meta:
#         model = TimesheetEntry
#         fields = ['project', 'task', 'date', 'hours', 'description', 'billable']
#         widgets = {
#             'date': forms.DateInput(attrs={'type': 'date'}),
#             'description': forms.Textarea(attrs={'rows': 3}), }

#     def __init__(self, *args, **kwargs):
#         self.employee = kwargs.pop('employee', None)
#         super().__init__(*args, **kwargs)

#         # Filter projects based on allocation
#         if self.employee:
#             allocated_projects = ProjectAllocation.objects.filter(
#                 employee=self.employee
#             ).values_list('project_id', flat=True)

#             self.fields['project'].queryset = Project.objects.filter(id__in=allocated_projects,is_archived=False)

#         # Default: no tasks until project selected
#         self.fields['task'].queryset = Task.objects.none()

#         # When project selected (POST or GET)
#         if 'project' in self.data:
#             try:
#                 project_id = int(self.data.get('project'))
#                 self.fields['task'].queryset = Task.objects.filter(project_id=project_id)
#             except (ValueError, TypeError):
#                 pass

#         # When editing existing entry
#         elif self.instance.pk and self.instance.project:
#             self.fields['task'].queryset = Task.objects.filter(
#                 project=self.instance.project)

#     def clean(self):
#         cleaned_data = super().clean()

#         if self.employee and not self.errors:
#             self.instance.employee = self.employee
#             self.instance.project = cleaned_data.get('project')
#             self.instance.date = cleaned_data.get('date')

#             try:
#                 self.instance.clean()
#             except ValidationError as e:
#                 raise forms.ValidationError(e.messages)

#         return cleaned_data
class TimesheetEntryForm(forms.ModelForm):
    new_task_title = forms.CharField(
        max_length=200,
        required=False,
        widget=forms.TextInput(attrs={
            'placeholder': 'Type new task title (e.g. Design Dashboard, Fix Auth Bug)...',
            'id': 'id_new_task_title',
            'autocomplete': 'off',
        })
    )

    class Meta:
        model = TimesheetEntry
        fields = ['project', 'task', 'date', 'hours', 'description', 'billable']
        widgets = {
            'date': forms.DateInput(attrs={'type': 'date'}),
            'description': forms.Textarea(attrs={'rows': 3}),
        }

    def __init__(self, *args, **kwargs):
        self.employee = kwargs.pop('employee', None)
        self.user = kwargs.pop('user', None)
        if not self.user and self.employee:
            self.user = getattr(self.employee, 'user', None)
        self.is_fixed = kwargs.pop('is_fixed', False)
        super().__init__(*args, **kwargs)

        # Allow user to either select an existing task or type a new task title
        self.fields['task'].required = False

        if self.employee:
            # Admin / Manager / Superuser → show all non-archived projects
            if self.employee.role in ['ADMIN', 'MANAGER'] or self.employee.user.is_superuser:
                self.fields['project'].queryset = Project.objects.filter(is_archived=False)
            else:
                # Employee → only allocated projects
                allocated_projects = ProjectAllocation.objects.filter(
                    employee=self.employee
                ).values_list('project_id', flat=True)

                self.fields['project'].queryset = Project.objects.filter(
                    id__in=allocated_projects,
                    is_archived=False
                )

        else:
            # fallback: empty queryset
            self.fields['project'].queryset = Project.objects.none()

        # Default: no tasks until project selected
        self.fields['task'].queryset = Task.objects.none()

        # Determine selected task / project from POST data, initial values, or instance
        task_id = None
        if 'task' in self.data:
            try:
                task_id = int(self.data.get('task'))
            except (ValueError, TypeError):
                pass
        elif self.initial.get('task'):
            try:
                task_id = int(self.initial.get('task'))
            except (ValueError, TypeError):
                pass
        elif self.instance.pk and self.instance.task:
            task_id = self.instance.task.id

        project_id = None
        if 'project' in self.data:
            try:
                project_id = int(self.data.get('project'))
            except (ValueError, TypeError):
                pass
        elif self.initial.get('project'):
            try:
                project_id = int(self.initial.get('project'))
            except (ValueError, TypeError):
                pass
        elif self.instance.pk and self.instance.project:
            project_id = self.instance.project.id

        # If task_id is specified but project_id is not set, derive project_id from the task
        if task_id and not project_id:
            try:
                task_obj = Task.objects.select_related('project').get(id=task_id)
                project_id = task_obj.project_id
            except Task.DoesNotExist:
                pass

        if project_id:
            # Guarantee the selected project is included in project queryset
            self.fields['project'].queryset = (
                self.fields['project'].queryset | Project.objects.filter(id=project_id)
            ).distinct()
            task_qs = Task.objects.filter(project_id=project_id).exclude(status='COMPLETED')
            if self.instance.pk and self.instance.task_id:
                task_qs = Task.objects.filter(
                    models.Q(project_id=project_id) & (~models.Q(status='COMPLETED') | models.Q(pk=self.instance.task_id))
                )
            self.fields['task'].queryset = task_qs
            self.initial['project'] = project_id

        if task_id:
            self.initial['task'] = task_id

        # Lock/Disable project and task if is_fixed is requested or when logging for a specific task
        if self.is_fixed or (self.initial.get('project') and self.initial.get('task')):
            self.is_fixed = True
            self.fields['project'].disabled = True
            self.fields['task'].disabled = True

        # Light theme input styling
        for name, field in self.fields.items():
            if not isinstance(field.widget, (forms.CheckboxInput, forms.FileInput)):
                cls = "w-full bg-white border border-slate-300 rounded-xl px-3.5 py-2.5 text-sm text-slate-900 focus:ring-2 focus:ring-blue-500 focus:border-blue-500 transition-all shadow-2xs"
                if name == 'new_task_title':
                    cls = "w-full bg-white border border-blue-300 rounded-xl pl-9 pr-8 py-2.5 text-xs font-semibold text-slate-900 placeholder:text-slate-400 focus:ring-2 focus:ring-blue-500 focus:border-blue-500 transition-all shadow-2xs"
                if field.disabled:
                    cls = "w-full bg-slate-100 border border-slate-300 rounded-xl px-3.5 py-2.5 text-sm text-slate-700 font-semibold cursor-not-allowed pointer-events-none"
                field.widget.attrs.update({"class": cls})

    def clean(self):
        cleaned_data = super().clean()
        if self.employee:
            self.instance.employee = self.employee

        proj = cleaned_data.get('project')
        if not proj and self.is_fixed and self.initial.get('project'):
            proj_id = self.initial.get('project')
            proj = Project.objects.filter(id=proj_id).first()

        if proj:
            self.instance.project = proj
            cleaned_data['project'] = proj

        task = cleaned_data.get('task')
        new_task_title = cleaned_data.get('new_task_title', '').strip()

        # If user typed a brand-new task title, create or resolve it in parallel!
        if new_task_title:
            if not proj:
                self.add_error('project', 'Please select a project before creating a task.')
            else:
                existing_task = Task.objects.filter(project=proj, title__iexact=new_task_title).first()
                if existing_task:
                    task = existing_task
                else:
                    creator_user = self.user or getattr(self.employee, 'user', None)
                    task = Task.objects.create(
                        project=proj,
                        title=new_task_title,
                        status='IN_PROGRESS',
                        created_by=creator_user,
                        assigned_to=self.employee,
                        estimated_hours=cleaned_data.get('hours') or 0
                    )
                cleaned_data['task'] = task
                self.instance.task = task
        elif not task and self.is_fixed and self.initial.get('task'):
            task_id = self.initial.get('task')
            task = Task.objects.filter(id=task_id).first()

        # Validate that either an existing task or a new task was provided
        if not task and not new_task_title:
            self.add_error('task', 'Please select an existing task or type a new task title.')

        if task:
            self.instance.task = task
            cleaned_data['task'] = task

        if cleaned_data.get('date'):
            self.instance.date = cleaned_data.get('date')

        return cleaned_data
from django import forms
from .models import Task, Employee


class TaskForm(forms.ModelForm):
    # images = MultipleFileField(required=False)


    class Meta:
        model = Task
        fields = [
            "project",
            "title",
            "description",
            "milestone",
            "assigned_to",
            "status",
            "pending_reason",
            "estimated_hours",
            "due_date"
        ]
        widgets = {
            "due_date": forms.DateInput(attrs={"type": "date"}),
            "description": forms.Textarea(attrs={"rows": 3}),
            "pending_reason": forms.Textarea(attrs={
                "rows": 2,
                "placeholder": "Explain why this task is pending (e.g. waiting for API credentials)..."
            }),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        # Default empty
        self.fields["milestone"].queryset = Milestone.objects.none()
        self.fields["assigned_to"].queryset = Employee.objects.none()

        # Determine selected project from POST data, initial values, or instance
        project_id = None
        if "project" in self.data:
            try:
                project_id = int(self.data.get("project"))
            except (ValueError, TypeError):
                pass
        elif self.initial.get("project"):
            try:
                project_id = int(self.initial.get("project"))
            except (ValueError, TypeError):
                pass
        elif self.instance.pk and self.instance.project:
            project_id = self.instance.project.id

        if project_id:
            # Milestones of selected project
            milestone_qs = Milestone.objects.filter(project_id=project_id)
            if self.instance.pk and self.instance.milestone:
                milestone_qs = milestone_qs | Milestone.objects.filter(id=self.instance.milestone.id)
            self.fields["milestone"].queryset = milestone_qs.distinct()

            # Allocated employees
            allocated = ProjectAllocation.objects.filter(project_id=project_id).values_list("employee_id", flat=True)
            employee_qs = Employee.objects.filter(id__in=allocated, is_active=True)
            if self.instance.pk and self.instance.assigned_to:
                employee_qs = employee_qs | Employee.objects.filter(id=self.instance.assigned_to.id)
            self.fields["assigned_to"].queryset = employee_qs.distinct()

        # Styling
        for field in self.fields.values():
            if not isinstance(field.widget, (forms.CheckboxInput, forms.FileInput)):
                field.widget.attrs.update({
                    "class": "w-full bg-white border border-slate-300 rounded-xl px-3.5 py-2.5 text-sm text-slate-900 focus:ring-2 focus:ring-blue-500 focus:border-blue-500 transition-all shadow-2xs"
                })

    def clean(self):
        cleaned_data = super().clean()
        status = cleaned_data.get("status")
        pending_reason = (cleaned_data.get("pending_reason") or "").strip()

        if status == "PENDING" and not pending_reason:
            self.add_error(
                "pending_reason",
                "Please provide a reason why this task is pending."
            )
        cleaned_data["pending_reason"] = pending_reason
        return cleaned_data

class MilestoneForm(forms.ModelForm):
    class Meta:
        model = Milestone
        fields = [
            "project",
            "name",
            "start_date",
            "due_date",
        ]

        widgets = {
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "due_date": forms.DateInput(attrs={"type": "date"}),
        }
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)

        for field in self.fields.values():
            if not isinstance(field.widget, (forms.CheckboxInput, forms.FileInput)):
                field.widget.attrs.update({
                    "class": "w-full bg-white border border-slate-300 rounded-xl px-3.5 py-2.5 text-sm text-slate-900 focus:ring-2 focus:ring-blue-500 focus:border-blue-500 transition-all shadow-2xs"
                })

class DocumentForm(forms.ModelForm):
    class Meta:
        model = Document
        fields = ['name', 'file']
from django.forms import inlineformset_factory

MilestoneFormSet = inlineformset_factory(
    Project,
    Milestone,
    form=MilestoneForm,
    extra=0,
    can_delete=True

)

DocumentFormSet = inlineformset_factory(
    Project,
    Document,
    form=DocumentForm,
    extra=0,
    can_delete=True
)


# Add this at bottom of your forms.py

class PosterForm(forms.ModelForm):
    class Meta:
        model = Poster
        fields = ['title', 'logo', 'content_image']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        # Apply your UI styling
        for field in self.fields.values():
            if not isinstance(field.widget, (forms.CheckboxInput, forms.FileInput)):
                field.widget.attrs.update({
                    "class": "w-full bg-white border border-slate-300 rounded-xl px-3.5 py-2.5 text-sm text-slate-900 focus:ring-2 focus:ring-blue-500 focus:border-blue-500 transition-all shadow-2xs"
                })

class VideoPosterForm(forms.ModelForm):
    class Meta:
        model = Poster
        fields = ['title', 'logo', 'content_video']


class ImportFileForm(forms.Form):
    file = forms.FileField(
        label="Select File",
        help_text="Supported formats: CSV (.csv), Excel (.xlsx, .xls)",
        widget=forms.FileInput(attrs={
            'accept': '.csv, application/vnd.openxmlformats-officedocument.spreadsheetml.sheet, application/vnd.ms-excel',
            'class': 'block w-full text-sm text-slate-500 file:mr-4 file:py-2.5 file:px-4 file:rounded-xl file:border-0 file:text-sm file:font-semibold file:bg-blue-50 file:text-blue-700 hover:file:bg-blue-100 cursor-pointer border border-slate-200 rounded-xl bg-white'
        })
    )


class ProjectServerCredentialForm(forms.ModelForm):
    class Meta:
        model = ProjectServerCredential
        fields = [
            'project', 'name', 'environment', 'server_type',
            'host_or_ip', 'port', 'username', 'password_or_token',
            'url', 'database_name', 'ssh_key_or_notes', 'is_active'
        ]
        widgets = {
            'ssh_key_or_notes': forms.Textarea(attrs={'rows': 3, 'placeholder': 'SSH private key or command instructions...'}),
            'password_or_token': forms.TextInput(attrs={'placeholder': 'Password, Secret or API Token'}),
            'host_or_ip': forms.TextInput(attrs={'placeholder': 'e.g. 192.168.1.100 or api.client.com'}),
            'name': forms.TextInput(attrs={'placeholder': 'e.g. Production Web Server, Staging API'}),
            'username': forms.TextInput(attrs={'placeholder': 'e.g. ubuntu, root, admin'}),
            'port': forms.TextInput(attrs={'placeholder': '22, 80, 443, 3306'}),
            'url': forms.TextInput(attrs={'placeholder': 'https://panel.client.com or login URL'}),
            'database_name': forms.TextInput(attrs={'placeholder': 'e.g. client_db_prod'}),
        }

    def __init__(self, *args, **kwargs):
        project_id = kwargs.pop('project_id', None)
        super().__init__(*args, **kwargs)

        if project_id:
            self.fields['project'].initial = project_id

        for field in self.fields.values():
            if not isinstance(field.widget, (forms.CheckboxInput, forms.FileInput)):
                field.widget.attrs.update({
                    "class": "w-full bg-white border border-slate-300 rounded-xl px-3.5 py-2.5 text-sm text-slate-900 focus:ring-2 focus:ring-blue-500 focus:border-blue-500 transition-all shadow-2xs"
                })


class ProjectDevOpsRunbookForm(forms.ModelForm):
    class Meta:
        model = ProjectDevOpsRunbook
        fields = [
            'ssh_command', 'server_password', 'project_directory', 'virtualenv_path',
            'live_domain', 'admin_login_url', 'github_repo_url', 'git_token_or_pat',
            'deployment_commands', 'service_restart_command', 'pip_requirements',
            'env_variables', 'notes'
        ]
        widgets = {
            'ssh_command': forms.TextInput(attrs={'placeholder': 'e.g. ssh root@82.29.160.180'}),
            'server_password': forms.TextInput(attrs={'placeholder': 'e.g. Car@12345bon'}),
            'project_directory': forms.TextInput(attrs={'placeholder': 'e.g. /home/ubuntu/crm/crm-backend'}),
            'virtualenv_path': forms.TextInput(attrs={'placeholder': 'e.g. source /home/ubuntu/crm/crm-backend/env/bin/activate'}),
            'live_domain': forms.TextInput(attrs={'placeholder': 'e.g. https://carbon-crm-test.carbongurukulam.in'}),
            'admin_login_url': forms.TextInput(attrs={'placeholder': 'e.g. https://carbon-crm-test.carbongurukulam.in/admin/'}),
            'github_repo_url': forms.TextInput(attrs={'placeholder': 'e.g. https://github.com/organization/crm-repo.git'}),
            'git_token_or_pat': forms.TextInput(attrs={'placeholder': 'e.g. ghp_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx'}),
            'deployment_commands': forms.Textarea(attrs={
                'rows': 4,
                'placeholder': 'e.g.\ngit init\ngit remote add origin <repo_url>\ngit pull origin dev\npython3 manage.py migrate\npython3 manage.py collectstatic --noinput',
                'class': 'font-mono text-xs'
            }),
            'service_restart_command': forms.TextInput(attrs={'placeholder': 'e.g. sudo systemctl restart vibe9k_oms'}),
            'pip_requirements': forms.Textarea(attrs={
                'rows': 3,
                'placeholder': 'e.g. celery, daphne, django-cors-headers, django-filter, gunicorn',
                'class': 'font-mono text-xs'
            }),
            'env_variables': forms.Textarea(attrs={
                'rows': 4,
                'placeholder': 'e.g.\nDEBUG=False\nSECRET_KEY=...\nDATABASE_URL=postgres://...',
                'class': 'font-mono text-xs'
            }),
            'notes': forms.Textarea(attrs={
                'rows': 3,
                'placeholder': 'e.g. Nginx config location /etc/nginx/sites-available/, port 8000 reverse proxy...'
            }),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            if not isinstance(field.widget, (forms.CheckboxInput, forms.FileInput)):
                existing_class = field.widget.attrs.get('class', '')
                field.widget.attrs['class'] = (
                    f"w-full bg-white border border-slate-300 rounded-xl px-3.5 py-2.5 text-sm text-slate-900 focus:ring-2 focus:ring-blue-500 focus:border-blue-500 transition-all shadow-2xs {existing_class}"
                ).strip()


class ProjectTabPermissionForm(forms.ModelForm):
    class Meta:
        model = ProjectTabPermission
        fields = [
            'can_view_tracker', 'can_view_servers', 'can_view_milestones',
            'can_view_documents', 'can_view_devops', 'can_view_bugs'
        ]
        widgets = {
            'can_view_tracker': forms.CheckboxInput(attrs={'class': 'w-4 h-4 text-blue-600 rounded border-slate-300 focus:ring-blue-500'}),
            'can_view_servers': forms.CheckboxInput(attrs={'class': 'w-4 h-4 text-blue-600 rounded border-slate-300 focus:ring-blue-500'}),
            'can_view_milestones': forms.CheckboxInput(attrs={'class': 'w-4 h-4 text-blue-600 rounded border-slate-300 focus:ring-blue-500'}),
            'can_view_documents': forms.CheckboxInput(attrs={'class': 'w-4 h-4 text-blue-600 rounded border-slate-300 focus:ring-blue-500'}),
            'can_view_devops': forms.CheckboxInput(attrs={'class': 'w-4 h-4 text-blue-600 rounded border-slate-300 focus:ring-blue-500'}),
            'can_view_bugs': forms.CheckboxInput(attrs={'class': 'w-4 h-4 text-rose-600 rounded border-slate-300 focus:ring-rose-500'}),
        }


class BugForm(forms.ModelForm):
    class Meta:
        model = Bug
        fields = [
            'project', 'milestone', 'task', 'title', 'module_or_page',
            'bug_type', 'severity', 'priority', 'status', 'environment',
            'assigned_to', 'due_date',
            'description', 'steps_to_reproduce', 'expected_result', 'actual_result',
        ]
        widgets = {
            'title': forms.TextInput(attrs={'placeholder': 'Short, clear summary of the bug (e.g. Login button unresponsive on mobile)'}),
            'module_or_page': forms.TextInput(attrs={'placeholder': 'e.g. /login/, Checkout API, Dashboard header'}),
            'due_date': forms.DateInput(attrs={'type': 'date'}),
            'description': forms.Textarea(attrs={'rows': 2, 'placeholder': 'Additional context, browser/OS info, or impact...'}),
            'steps_to_reproduce': forms.Textarea(attrs={'rows': 3, 'placeholder': '1. Go to ...\n2. Click on ...\n3. Observe error'}),
            'expected_result': forms.Textarea(attrs={'rows': 2, 'placeholder': 'What should happen...'}),
            'actual_result': forms.Textarea(attrs={'rows': 2, 'placeholder': 'What actually happened...'}),
        }

    def __init__(self, *args, **kwargs):
        project_id = kwargs.pop('project_id', None)
        super().__init__(*args, **kwargs)

        # Allow assigning to any active employee in the system
        self.fields['assigned_to'].queryset = Employee.objects.filter(
            is_active=True
        ).select_related('user').order_by('user__first_name', 'user__username')
        self.fields['assigned_to'].empty_label = "— Unassigned —"

        self.fields['project'].queryset = Project.objects.filter(
            is_archived=False
        ).order_by('-start_date', 'name')

        if project_id:
            self.fields['project'].initial = project_id
            self.fields['milestone'].queryset = Milestone.objects.filter(project_id=project_id).order_by('due_date')
            self.fields['task'].queryset = Task.objects.filter(project_id=project_id).order_by('-id')
        elif self.instance and self.instance.pk and self.instance.project_id:
            self.fields['milestone'].queryset = Milestone.objects.filter(project_id=self.instance.project_id).order_by('due_date')
            self.fields['task'].queryset = Task.objects.filter(project_id=self.instance.project_id).order_by('-id')
        else:
            self.fields['milestone'].queryset = Milestone.objects.select_related('project').order_by('due_date')
            self.fields['task'].queryset = Task.objects.select_related('project').order_by('-id')

        # Respect posted project when validating milestone/task dynamically
        if self.data.get('project'):
            try:
                pid = int(self.data.get('project'))
                self.fields['milestone'].queryset = Milestone.objects.filter(project_id=pid).order_by('due_date')
                self.fields['task'].queryset = Task.objects.filter(project_id=pid).order_by('-id')
            except (ValueError, TypeError):
                pass

        for name, field in self.fields.items():
            if not isinstance(field.widget, (forms.CheckboxInput, forms.FileInput)):
                field.widget.attrs.update({
                    'class': 'w-full bg-white border border-slate-300 rounded-xl px-3.5 py-2.5 text-sm text-slate-900 focus:ring-2 focus:ring-rose-500 focus:border-rose-500 transition-all shadow-2xs'
                })


class BugCommentForm(forms.ModelForm):
    class Meta:
        model = BugComment
        fields = ['comment']
        widgets = {
            'comment': forms.Textarea(attrs={
                'rows': 3,
                'placeholder': 'Write a comment, test note, or fix update...',
                'class': 'w-full bg-white border border-slate-300 rounded-xl px-3.5 py-2.5 text-sm text-slate-900 focus:ring-2 focus:ring-rose-500 focus:border-rose-500 transition-all shadow-2xs'
            })
        }

