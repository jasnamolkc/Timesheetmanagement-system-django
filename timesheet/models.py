from django.db import models, transaction
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.utils import timezone

class Employee(models.Model):
    ROLE_CHOICES = (
        ('ADMIN', 'Admin'),
        ('MANAGER', 'Manager'),
        ('EMPLOYEE', 'Employee'),
    )
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='employee')
    role = models.CharField(max_length=10, choices=ROLE_CHOICES, default='EMPLOYEE')
    employee_id = models.CharField(max_length=20, unique=True)
    employee_code = models.CharField(max_length=20, unique=True, editable=False)
    STATUS_CHOICES = (
        ('PENDING', 'Pending'),
        ('APPROVED', 'Approved'),
    )
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='PENDING')
    is_active = models.BooleanField(default=True)
    encrypted_password = models.CharField(max_length=500, blank=True, null=True)

    def set_raw_password(self, raw_password):
        if not raw_password:
            self.encrypted_password = None
            return
        from cryptography.fernet import Fernet
        import base64, hashlib
        from django.conf import settings
        key = base64.urlsafe_b64encode(hashlib.sha256(settings.SECRET_KEY.encode()).digest())
        f = Fernet(key)
        self.encrypted_password = f.encrypt(raw_password.encode('utf-8')).decode('utf-8')

    def get_raw_password(self):
        if not self.encrypted_password:
            return None
        try:
            from cryptography.fernet import Fernet
            import base64, hashlib
            from django.conf import settings
            key = base64.urlsafe_b64encode(hashlib.sha256(settings.SECRET_KEY.encode()).digest())
            f = Fernet(key)
            return f.decrypt(self.encrypted_password.encode('utf-8')).decode('utf-8')
        except Exception:
            return None

    def generate_employee_code(self):
        year = timezone.now().year

        if self.role == 'ADMIN':
            prefix = 'ADM'
        elif self.role == 'MANAGER':
            prefix = 'MGR'
        else:
            prefix = 'EMP'

        last_employee = Employee.objects.filter(
            employee_code__startswith=f"{prefix}-{year}"
        ).order_by('-employee_code').first()

        if last_employee:
            last_number = int(last_employee.employee_code.split('-')[-1])
            new_number = last_number + 1
        else:
            new_number = 1

        return f"{prefix}-{year}-{str(new_number).zfill(3)}"

    def save(self, *args, **kwargs):
        if not self.employee_code:
            self.employee_code = self.generate_employee_code()
        # 🔥 Auto-fill employee_id if empty (compatibility support)
        if not self.employee_id:
            self.employee_id = self.employee_code
        super().save(*args, **kwargs)
    
    def __str__(self):
        return f"{self.user.get_full_name()} ({self.employee_code})"
    # def save(self, *args, **kwargs):
    #     if not self.employee_code:
    #         with transaction.atomic():
    #             year = timezone.now().year
    #             prefix = f"EMP-{year}-"
    #             # Use select_for_update to handle concurrency safely
    #             last_employee = Employee.objects.filter(
    #                 employee_code__startswith=prefix
    #             ).select_for_update().order_by('-employee_code').first()

    #             if last_employee:
    #                 try:
    #                     last_num = int(last_employee.employee_code.split('-')[-1])
    #                     new_num = last_num + 1
    #                 except (ValueError, IndexError):
    #                     new_num = 1
    #             else:
    #                 new_num = 1

    #             self.employee_code = f"{prefix}{new_num:04d}"

    #             # Also auto-fill employee_id if it's empty to maintain compatibility
    #             if not self.employee_id:
    #                 self.employee_id = self.employee_code

    #     super().save(*args, **kwargs)

    # def __str__(self):
    #     return f"{self.user.get_full_name()} ({self.employee_code})"


from django.db.models import Q, Sum


class Project(models.Model):

    STATUS_CHOICES = (
        ('REQUIREMENT_ANALYSIS', 'Requirement Analysis'),
        ('DEVELOPMENT', 'Development'),
        ('TESTING', 'Testing'),
        ('DEPLOYMENT', 'Deployment'),
        ('COMPLETED', 'Completed'),
    )

    name = models.CharField(max_length=200)

    project_code = models.CharField(
        max_length=50,
        unique=True
    )
    logo = models.ImageField(
        upload_to='project_logos/',
        null=True,
        blank=True
    )

    status = models.CharField(
        max_length=25,
        choices=STATUS_CHOICES,
        default='REQUIREMENT_ANALYSIS'
    )

    description = models.TextField(blank=True)

    start_date = models.DateField()

    end_date = models.DateField(
        null=True,
        blank=True
    )

    is_archived = models.BooleanField(default=False)

    class Meta:
        ordering = ['-start_date', 'name']

    def clean(self):
        if self.start_date and self.end_date:
            if self.end_date < self.start_date:
                raise ValidationError(
                    "End date cannot be before start date."
                )

    def __str__(self):
        return f"{self.project_code} - {self.name}"

    @property
    def allocated_employees_count(self):
        today = timezone.now().date()

        return self.allocations.filter(
            Q(end_date__gte=today) | Q(end_date__isnull=True)
        ).count()
    @property
    def progress(self):
        total = self.tasks.count()
        if total == 0:
            return 0
        completed = self.tasks.filter(status="COMPLETED").count()
        return int((completed / total) * 100)
    @property
    def milestone_progress(self):
        total = self.milestones.count()
        if total == 0:
            return 0
        completed = self.milestones.filter(status="COMPLETED").count()
        return int((completed / total) * 100)

    @property
    def stage_step(self):
        stages = {
            'REQUIREMENT_ANALYSIS': 1,
            'DEVELOPMENT': 2,
            'TESTING': 3,
            'DEPLOYMENT': 4,
            'COMPLETED': 5
        }
        return stages.get(self.status, 1)

    @property
    def total_estimated_hours(self):
        return self.tasks.aggregate(total=Sum('estimated_hours'))['total'] or 0

    @property
    def total_logged_hours(self):
        return self.timesheets.aggregate(total=Sum('hours'))['total'] or 0

    @property
    def remaining_hours(self):
        est = float(self.total_estimated_hours or 0)
        logged = float(self.total_logged_hours or 0)
        return max(round(est - logged, 2), 0)

    @property
    def active_servers_count(self):
        return self.server_credentials.filter(is_active=True).count()

    @property
    def pending_requests_count(self):
        return self.allocation_requests.filter(status='PENDING').count()

    @property
    def pending_allocation_requests(self):
        return self.allocation_requests.filter(status='PENDING').select_related('employee__user')

class ProjectAllocation(models.Model):

    employee = models.ForeignKey(
        'Employee',
        on_delete=models.CASCADE,
        related_name='allocations'
    )

    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        related_name='allocations'
    )

    allocation_percentage = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True
    )

    role_in_project = models.CharField(max_length=100)

    start_date = models.DateField()

    end_date = models.DateField()

    class Meta:
        unique_together = ('employee', 'project', 'start_date')
        ordering = ['-start_date']

    def clean(self):

        existing_allocations = ProjectAllocation.objects.filter(
            employee=self.employee
        ).exclude(pk=self.pk)

        total_allocation = self.allocation_percentage or 0

        for alloc in existing_allocations:

            if not (self.end_date < alloc.start_date or self.start_date > alloc.end_date):

                total_allocation += alloc.allocation_percentage or 0

        # if total_allocation > 1000:
        #     raise ValidationError(
        #         f"Total allocation exceeds 1000% (currently {total_allocation}%)."
        #     )
        if self.end_date < self.start_date:
            raise ValidationError("End date cannot be before start date.")
    
    def __str__(self):
        return f"{self.employee.user.username} -> {self.project.project_code}"

class ProjectAllocationRequest(models.Model):
    STATUS_CHOICES = (
        ('PENDING', 'Pending'),
        ('APPROVED', 'Approved'),
        ('REJECTED', 'Rejected'),
    )

    employee = models.ForeignKey(
        'Employee',
        on_delete=models.CASCADE,
        related_name='allocation_requests'
    )
    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        related_name='allocation_requests'
    )
    reason = models.TextField(
        blank=True,
        help_text="Reason for requesting project allocation"
    )
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default='PENDING'
    )
    created_at = models.DateTimeField(auto_now_add=True)
    reviewed_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='reviewed_allocation_requests'
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    admin_notes = models.TextField(blank=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"Request: {self.employee.user.username} for {self.project.project_code} ({self.status})"

class Milestone(models.Model):

    STATUS_CHOICES = (
        ("PENDING", "Pending"),
        ("IN_PROGRESS", "In Progress"),
        ("COMPLETED", "Completed"),
    )

    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        related_name="milestones"
    )

    name = models.CharField(max_length=200)

    description = models.TextField(blank=True)

    start_date = models.DateField()

    due_date = models.DateField()

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="PENDING"
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["due_date"]

    def clean(self):
        if self.due_date < self.start_date:
            raise ValidationError("Milestone due date cannot be before start date.")

    def __str__(self):
        return f"{self.project.project_code} - {self.name}"

    @property
    def progress(self):
        total = self.tasks.count()
        if total == 0:
            return 0
        completed = self.tasks.filter(status="COMPLETED").count()
        return int((completed / total) * 100)

class Task(models.Model):

    STATUS_CHOICES = (
        ("PENDING", "Pending"),
        ("IN_PROGRESS", "In Progress"),
        ("COMPLETED", "Completed"),
    )
    milestone = models.ForeignKey(
        'Milestone',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="tasks"
    )

    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        related_name="tasks"
    )

    title = models.CharField(max_length=200)

    description = models.TextField(blank=True)

    assigned_to = models.ForeignKey(
        'Employee',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="tasks"
    )

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="PENDING"
    )

    estimated_hours = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=0
    )
    due_date = models.DateField(
        null=True,
        blank=True
    )
    created_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_tasks_user"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    def clean(self):
        if self.milestone and self.milestone.project != self.project:
            raise ValidationError(
                "Milestone must belong to the same project."
            )
        # Optional: Task due date should not exceed milestone due date
        if self.milestone and self.due_date:
            if self.due_date > self.milestone.due_date:
                raise ValidationError(
                    "Task due date cannot be later than milestone due date."
                )
    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

        # 🔹 Update milestone status automatically
        if self.milestone:
            tasks = self.milestone.tasks.all()

            if tasks.filter(status="IN_PROGRESS").exists():
                self.milestone.status = "IN_PROGRESS"

            elif tasks.filter(status="COMPLETED").count() == tasks.count():
                self.milestone.status = "COMPLETED"

            else:
                self.milestone.status = "PENDING"

            self.milestone.save()

    def __str__(self):
        return f"{self.project.project_code} - {self.title}"

class TaskImage(models.Model):

    task = models.ForeignKey(
        Task,
        on_delete=models.CASCADE,
        related_name="images"
    )

    image = models.ImageField(
        upload_to="task_images/"
    )

    uploaded_at = models.DateTimeField(
        auto_now_add=True
    )

    def __str__(self):
        return f"Image for {self.task.title}"
class TimesheetEntry(models.Model):

    employee = models.ForeignKey(
        'Employee',
        on_delete=models.CASCADE,
        related_name='timesheets'
    )

    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        related_name='timesheets'
    )

    task = models.ForeignKey(
        Task,
        on_delete=models.CASCADE,
        related_name='timesheets',
        null=True,
        blank=True
    )

    date = models.DateField(default=timezone.now)

    hours = models.DecimalField(
        max_digits=4,
        decimal_places=2
    )

    description = models.TextField()

    billable = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)

    updated_at = models.DateTimeField(auto_now=True)

    def clean(self):
        try:
            emp = self.employee
        except Exception:
            emp = None

        try:
            proj = self.project
        except Exception:
            proj = None

        try:
            tsk = self.task
        except Exception:
            tsk = None

        if emp and proj:
            is_super = getattr(getattr(emp, 'user', None), 'is_superuser', False)
            emp_role = getattr(emp, 'role', '')

            # ✅ Skip allocation check for Admin / Manager / Superuser
            if emp_role not in ['ADMIN', 'MANAGER'] and not is_super:
                if self.date:
                    is_allocated = ProjectAllocation.objects.filter(
                        employee=emp,
                        project=proj,
                        start_date__lte=self.date
                    ).filter(
                        Q(end_date__gte=self.date) | Q(end_date__isnull=True)
                    ).exists()

                    if not is_allocated:
                        code = proj.project_code if proj else ''
                        raise ValidationError(
                            f"Employee not allocated to project {code}"
                        )

        # Prevent logging for completed project
        if proj and proj.status == "COMPLETED":
            raise ValidationError("Cannot log time for completed project.")

        # Prevent logging for archived project
        if proj and proj.is_archived:
            raise ValidationError("Cannot log time for archived project.")

        # Check task belongs to project
        if tsk and proj and tsk.project_id != proj.id:
            raise ValidationError("Selected task does not belong to this project.")

        # Check daily hours limit
        if emp and self.date:
            existing_hours = TimesheetEntry.objects.filter(
                employee=emp,
                date=self.date
            ).exclude(pk=self.pk).aggregate(
                total_hours=Sum('hours')
            )['total_hours'] or 0

            hours_to_add = self.hours or 0

            if existing_hours + hours_to_add > 12:
                raise ValidationError("Total hours for this day cannot exceed 12.")

        if self.date:
            d_val = self.date.date() if hasattr(self.date, 'date') else self.date
            if d_val > timezone.now().date():
                raise ValidationError("Cannot log timesheet for future date.")

        if tsk and tsk.status == "COMPLETED":
            raise ValidationError("Cannot log hours for completed task.")

    def save(self, *args, **kwargs):

        self.full_clean()

        super().save(*args, **kwargs)

        # Auto complete project if all tasks finished
        project = self.project
        tasks = project.tasks.all()

        if tasks.exists() and not tasks.exclude(status="COMPLETED").exists():
            project.status = "COMPLETED"
            project.save()

    def __str__(self):
        return f"{self.employee.user.username} - {self.project.project_code} - {self.date}"
   
    @property
    def pending_hours(self):
        if not self.task:
            return 0

        estimated = self.task.estimated_hours or 0

        qs = TimesheetEntry.objects.filter(
            project=self.project,
            task=self.task
        )

        # if self.pk:
        #     qs = qs.exclude(pk=self.pk)

        total_logged = qs.aggregate(total=Sum('hours'))['total'] or 0

        return max(estimated - total_logged, 0)
class Document(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="documents")
    file = models.FileField(upload_to="project_docs/")
    name = models.CharField(max_length=255)
    uploaded_at = models.DateTimeField(auto_now_add=True)
# models.py
class Poster(models.Model):
    title = models.CharField(max_length=255)
    logo = models.ImageField(upload_to='logos/')
    content_image = models.ImageField(upload_to='content/')
    content_video = models.FileField(upload_to='videos/content/', null=True, blank=True)

    video_thumbnail = models.ImageField(
        upload_to='videos/thumbnails/',
        null=True,
        blank=True
    )
    instagram_image = models.ImageField(upload_to='posters/insta/', null=True, blank=True)
    whatsapp_image = models.ImageField(upload_to='posters/whatsapp/', null=True, blank=True)
    facebook_image = models.ImageField(upload_to='posters/facebook/', null=True, blank=True)
     # 🔥 NEW OUTPUT VIDEOS
    video_instagram = models.FileField(upload_to='videos/insta/', null=True, blank=True)
    video_whatsapp = models.FileField(upload_to='videos/whatsapp/', null=True, blank=True)
    video_facebook = models.FileField(upload_to='videos/facebook/', null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class ProjectServerCredential(models.Model):
    ENVIRONMENT_CHOICES = (
        ('PRODUCTION', 'Production'),
        ('STAGING', 'Staging'),
        ('DEVELOPMENT', 'Development'),
        ('TESTING', 'Testing / QA'),
        ('UAT', 'UAT'),
    )
    SERVER_TYPE_CHOICES = (
        ('WEB', 'Web Server / App'),
        ('DATABASE', 'Database Server'),
        ('API', 'API / Backend Service'),
        ('SSH_FTP', 'SSH / SFTP Access'),
        ('PANEL', 'Control Panel / Hosting'),
        ('OTHER', 'Other Service'),
    )

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='server_credentials')
    name = models.CharField(max_length=200, help_text="e.g. Main Production Server, Staging API")
    environment = models.CharField(max_length=20, choices=ENVIRONMENT_CHOICES, default='PRODUCTION')
    server_type = models.CharField(max_length=20, choices=SERVER_TYPE_CHOICES, default='WEB')
    host_or_ip = models.CharField(max_length=255, help_text="Host IP or Domain")
    port = models.CharField(max_length=10, blank=True, null=True, help_text="e.g. 22, 80, 443, 3306")
    username = models.CharField(max_length=150, blank=True, help_text="Username / login ID")
    password_or_token = models.CharField(max_length=255, blank=True, help_text="Password, API Token, or Secret")
    ssh_key_or_notes = models.TextField(blank=True, help_text="SSH private key, access commands, or notes")
    database_name = models.CharField(max_length=100, blank=True, null=True, help_text="Database name if applicable")
    url = models.CharField(max_length=255, blank=True, help_text="Web Console / Login URL")
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="created_credentials")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-environment', 'name']

    def __str__(self):
        return f"{self.project.project_code} - {self.name} ({self.get_environment_display()})"
