from .models import ProjectAllocationRequest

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
    else:
        context['user_pending_request_project_ids'] = []

    return context
