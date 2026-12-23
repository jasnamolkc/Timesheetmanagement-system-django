from django.urls import path
from django.contrib.auth import views as auth_views
from . import views

urlpatterns = [
    path('', views.DashboardView.as_view(), name='dashboard'),
    path('login/', auth_views.LoginView.as_view(template_name='registration/login.html'), name='login'),
    path('logout/', auth_views.LogoutView.as_view(), name='logout'),
    path('register/', views.RegisterView.as_view(), name='register'),

    # Projects
    path('projects/', views.ProjectListView.as_view(), name='project_list'),
    path('projects/<int:pk>/', views.project_detail, name='project_detail'),
    path('projects/create/', views.ProjectCreateView.as_view(), name='project_create'),
    path('projects/<int:pk>/edit/', views.ProjectUpdateView.as_view(), name='project_edit'),
    path('projects/<int:pk>/archive/', views.ProjectArchiveView.as_view(), name='project_archive'),
    path('projects/<int:project_id>/allocate/',views.allocate_employee,name='allocate_employee'),
    path("projects/<int:pk>/milestones/", views.project_milestones, name="project_milestones"),
    path("projects/<int:pk>/documents/", views.project_documents, name="project_documents"),
    path("projects/<int:project_id>/documents/create/", views.document_create, name="document_create"),
    path("projects/<int:pk>/tracker/", views.project_tracker, name="project_tracker"),
    path("projects/<int:pk>/update-stage/", views.project_update_stage, name="project_update_stage"),
    path("projects/<int:pk>/servers/", views.project_servers, name="project_servers"),
    path("projects/<int:project_id>/servers/create/", views.server_create, name="project_server_create"),
    path("projects/<int:pk>/devops/", views.project_devops, name="project_devops"),
    path("projects/<int:pk>/devops/edit/", views.project_devops_edit, name="project_devops_edit"),
    path("projects/<int:pk>/permissions/", views.project_tab_permissions, name="project_tab_permissions"),
    path("projects/<int:pk>/permissions/<int:employee_id>/toggle/", views.project_tab_permissions_toggle, name="project_tab_permissions_toggle"),

    # Server Credentials
    path("credentials/", views.server_credentials_list, name="server_credentials_list"),
    path("servers/create/", views.server_create, name="server_create"),
    path("servers/<int:pk>/edit/", views.server_edit, name="server_edit"),
    path("servers/<int:pk>/delete/", views.server_delete, name="server_delete"),


    # Allocations
    path('allocations/', views.AllocationListView.as_view(), name='allocation_list'),
    path('allocations/create/', views.AllocationCreateView.as_view(), name='allocation_create'),
    path('allocations/<int:pk>/edit/', views.AllocationUpdateView.as_view(), name='allocation_edit'),
    path('allocations/<int:pk>/delete/', views.AllocationDeleteView.as_view(), name='allocation_delete'),

    # Allocation Requests
    path('allocations/request/', views.ProjectAllocationRequestCreateView.as_view(), name='request_allocation'),
    path('allocations/request/<int:project_id>/', views.ProjectAllocationRequestCreateView.as_view(), name='request_project_allocation'),
    path('allocations/requests/', views.allocation_requests_list, name='allocation_requests_list'),
    path('projects/<int:project_id>/allocation-requests/', views.project_allocation_requests, name='project_allocation_requests'),
    path('allocations/request/<int:pk>/approve/', views.approve_allocation_request, name='approve_allocation_request'),
    path('allocations/request/<int:pk>/reject/', views.reject_allocation_request, name='reject_allocation_request'),

    # Timesheets
    path('timesheets/', views.TimesheetListView.as_view(), name='timesheet_list'),
    path('timesheets/create/', views.TimesheetCreateView.as_view(), name='timesheet_create'),
    path('timesheet/create/', views.TimesheetCreateView.as_view()),
    path('timesheets/import/', views.timesheet_import, name='timesheet_import'),
    path('timesheets/import/template/', views.timesheet_import_template, name='timesheet_import_template'),
    path('timesheets/<int:pk>/edit/', views.TimesheetUpdateView.as_view(), name='timesheet_edit'),
    path('timesheets/<int:pk>/delete/', views.TimesheetDeleteView.as_view(), name='timesheet_delete'),
    path("timesheet/filter-list/", views.timesheet_filter_list, name="timesheet_filter_list"),
    path("timesheet/calendar/", views.timesheet_calendar_view, name="timesheet_calendar"),
    path("timesheet/day-modal/", views.timesheet_day_modal_view, name="timesheet_day_modal"),

    # Reports
    path('reports/', views.SummaryReportView.as_view(), name='summary_report'),
    path('reports/export/', views.ExportCSVView.as_view(), name='export_csv'),

    #Employee
    path("employees/", views.EmployeeListView.as_view(), name="employee_list"),
    path("employees/<int:pk>/overview/", views.employee_overview, name="employee_overview"),
    path("employees/<int:pk>/approve/", views.approve_employee, name="approve_employee"),
    path("employees/<int:pk>/password/", views.update_employee_password, name="update_employee_password"),
    path("employees-by-project/<int:project_id>/",views.employees_by_project,name="employees_by_project"),

    # Tasks
    path("tasks/", views.task_page, name="task_page"),
    path("tasks/list/", views.task_list, name="task_list"),
    path("tasks/create/", views.TaskCreateView.as_view(), name="task_create"),
    path("tasks/import/", views.task_import, name="task_import"),
    path("tasks/import/template/", views.task_import_template, name="task_import_template"),
    path("tasks/<int:pk>/edit/", views.TaskUpdateView.as_view(), name="task_update"),
    path("tasks/<int:id>/delete/", views.task_delete, name="task_delete"),
    path("tasks/by-project/<int:project_id>/", views.tasks_by_project, name="tasks_by_project"),
    path("tasks/<int:pk>/", views.TaskDetailView.as_view(), name="task_detail"),


    path("milestones/", views.milestone_list, name="milestone_list"),
    path("milestone/create/", views.milestone_create, name="milestone_create"),
    path("milestone/<int:pk>/edit/", views.milestone_update, name="milestone_update"),
    path("milestone/<int:pk>/delete/", views.milestone_delete, name="milestone_delete"),
    path("milestones-by-project/<int:project_id>/",views.milestones_by_project,name="milestones_by_project"),

    path("delete-task-image/<int:pk>/", views.delete_task_image, name="delete_task_image"),

    path('poster/', views.poster_list, name='poster_list'),
    path('poster/create/', views.create_poster, name='create_poster'),
    path('poster/<int:pk>/', views.poster_detail, name='poster_detail'),
    path('poster/<int:pk>/download/', views.download_all, name='download_all'),

    path('poster/video/create/', views.create_video_poster, name='create_video_poster'),
    path('poster/video/<int:pk>/', views.poster_video_detail, name='poster_video_detail'),

    path("timesheet/day-details/",views.timesheet_day_details,name="timesheet_day_details"),

    # Bug Tracker (uBugTrack)
    path("bugs/", views.bug_list, name="bug_list"),
    path("bugs/create/", views.bug_create, name="bug_create"),
    path("bugs/<int:pk>/", views.bug_detail, name="bug_detail"),
    path("bugs/<int:pk>/edit/", views.bug_edit, name="bug_edit"),
    path("bugs/<int:pk>/delete/", views.bug_delete, name="bug_delete"),
    path("bugs/<int:pk>/quick-update/", views.bug_quick_update, name="bug_quick_update"),
    path("bugs/<int:pk>/comment/", views.bug_add_comment, name="bug_add_comment"),
    path("bugs/attachment/<int:pk>/delete/", views.bug_delete_attachment, name="bug_delete_attachment"),
    path("projects/<int:pk>/bugs/", views.project_bugs, name="project_bugs"),
    path("projects/<int:project_id>/bugs/create/", views.bug_create, name="project_bug_create"),
]
