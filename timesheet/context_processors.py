from .models import ProjectAllocationRequest, Bug

def allocation_notifications(request):
    """
    Globally provide pending allocation request counts and user request states
    for navigation badges and access controls.
    """
    if not request.user.is_authenticated:
        return {}

    context = {}
    is_admin = request.user.is_superuser or (
        hasattr(request.user, 'employee') and request.user.employee.role in ['ADMIN', 'MANAGER']
    )

    if is_admin:
        context['pending_allocation_requests_count'] = ProjectAllocationRequest.objects.filter(status='PENDING').count()
    else:
        context['pending_allocation_requests_count'] = 0

    if hasattr(request.user, 'employee'):
        context['user_pending_request_project_ids'] = list(
            ProjectAllocationRequest.objects.filter(
                employee=request.user.employee,
                status='PENDING'
            ).values_list('project_id', flat=True)
        )
        context['assigned_open_bugs_count'] = Bug.objects.filter(
            assigned_to=request.user.employee
        ).exclude(status__in=['CLOSED', 'WONT_FIX']).count()
    else:
        context['user_pending_request_project_ids'] = []
        context['assigned_open_bugs_count'] = Bug.objects.exclude(
            status__in=['CLOSED', 'WONT_FIX']
        ).count() if is_admin else 0

    return context
