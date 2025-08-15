import re
import os
import uuid
import os.path as op
from datetime import datetime

from flask import Flask, render_template, request, redirect, url_for, flash, send_from_directory, jsonify
from markupsafe import Markup
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename

from flask_admin import Admin, BaseView, expose
from flask_admin.contrib.sqla import ModelView
from flask_login import LoginManager, UserMixin, login_user, logout_user, login_required, current_user

from flask_admin.form import FileUploadField
from wtforms_sqlalchemy.fields import QuerySelectField
from wtforms.fields import SelectField, SelectMultipleField
from wtforms.widgets import ListWidget, CheckboxInput

basedir = os.path.abspath(os.path.dirname(__file__))

# --- 1. إعدادات التطبيق الرئيسية ---
app = Flask(__name__)
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///' + os.path.join(basedir, 'site.db')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['SECRET_KEY'] = 'a_new_secret_key_for_the_project'
file_path = op.join(op.dirname(__file__), 'uploads')
receipt_path = op.join(op.dirname(__file__), 'uploads/receipts')
app.config['UPLOAD_FOLDER'] = file_path
app.config['RECEIPT_UPLOAD_FOLDER'] = receipt_path
os.makedirs(file_path, exist_ok=True)
os.makedirs(receipt_path, exist_ok=True)

# --- 2. تهيئة الإضافات ---
db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = 'login'
login_manager.login_message = 'يرجى تسجيل الدخول للوصول إلى هذه الصفحة.'
login_manager.login_message_category = 'info'
admin = Admin(app, name='لوحة التحكم', template_mode='bootstrap3')

# --- 3. تعريف نماذج قاعدة البيانات ---
enrollments = db.Table('enrollments',
    db.Column('user_id', db.Integer, db.ForeignKey('user.id'), primary_key=True),
    db.Column('course_id', db.Integer, db.ForeignKey('course.id'), primary_key=True)
)

class User(db.Model, UserMixin):
    id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String(150), nullable=False)
    phone = db.Column(db.String(20), unique=True, nullable=False)
    parent_phone = db.Column(db.String(20), nullable=False)
    governorate = db.Column(db.String(50), nullable=False)
    grade = db.Column(db.String(50), nullable=False)
    branch = db.Column(db.String(50), nullable=True)
    password_hash = db.Column(db.String(256), nullable=False)
    enrolled_courses = db.relationship('Course', secondary=enrollments, lazy='subquery',
        backref=db.backref('enrolled_users', lazy=True))
    def __repr__(self): return self.full_name

class Teacher(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(150), nullable=False)
    subjects_taught = db.Column(db.String(500), nullable=True)
    grades_taught = db.Column(db.String(100), nullable=True)
    branch_specialization = db.Column(db.String(100), nullable=True)
    def __repr__(self): return self.name

# <<< الجديد: موديل Subject >>>
class Subject(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False, unique=True)
    def __repr__(self): return self.name
# >>>---------------------------

class Course(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(150), nullable=False)
    description = db.Column(db.Text, nullable=True)
    thumbnail = db.Column(db.String(300), nullable=True, default='default.jpg')
    is_paid = db.Column(db.Boolean, default=False)
    price = db.Column(db.Float, nullable=True)
    grade = db.Column(db.String(50), nullable=False)
    subject_name = db.Column(db.String(100), nullable=False)
    teacher_id = db.Column(db.Integer, db.ForeignKey('teacher.id'), nullable=False)
    teacher = db.relationship('Teacher', backref='courses')
    videos = db.relationship('Video', back_populates='course', lazy=True, cascade="all, delete-orphan")
    def __repr__(self): return self.title

class Video(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    video_url = db.Column(db.String(300), nullable=False)
    course_id = db.Column(db.Integer, db.ForeignKey('course.id'), nullable=False)
    course = db.relationship('Course', back_populates='videos')
    def __repr__(self): return self.title

class VideoWatch(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    watch_count = db.Column(db.Integer, default=0)
    max_progress = db.Column(db.Integer, default=0)
    last_watched = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    video_id = db.Column(db.Integer, db.ForeignKey('video.id'), nullable=False)
    user = db.relationship('User', backref='watches')
    video = db.relationship('Video', backref='watches')
    __table_args__ = (db.UniqueConstraint('user_id', 'video_id', name='_user_video_uc'),)
    def __repr__(self): return f'{self.user.full_name} watched {self.video.title}'

class PurchaseOrder(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    receipt_image_url = db.Column(db.String(300), nullable=False)
    status = db.Column(db.String(50), default='pending')
    timestamp = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    course_id = db.Column(db.Integer, db.ForeignKey('course.id'), nullable=False)
    user = db.relationship('User', backref='purchase_orders')
    course = db.relationship('Course', backref=db.backref('purchase_orders', cascade='all, delete-orphan'))

# --- 4. تعريف الدوال المساعدة ---
def generate_unique_filename(model, file_data):
    ext = op.splitext(file_data.filename)[1]
    unique_name = f"{uuid.uuid4().hex}{ext}"
    return unique_name

# --- 5. تعريف واجهات لوحة التحكم ---
class UserView(ModelView):
    column_list = ('full_name', 'phone', 'grade', 'governorate'); column_labels = {'full_name': 'الاسم الكامل', 'phone': 'رقم الهاتف', 'grade': 'الصف', 'governorate': 'المحافظة'}; column_searchable_list = ('full_name', 'phone'); column_filters = ('grade', 'governorate'); can_create = False

class VideoView(ModelView):
    def _stats_formatter(view, context, model, name):
        stats_url = url_for('video_stats.details', video_id=model.id)
        return Markup(f'<a href="{stats_url}" class="btn btn-info btn-xs">عرض السجل</a>')
    def course_query_factory(): return Course.query.all()
    def get_course_label(course): return course.title
    column_list = ['title', 'course', 'stats']; column_labels = {'title': 'عنوان الفيديو', 'course': 'الكورس', 'stats': 'سجل التفاعل'}; column_formatters = {'stats': _stats_formatter}
    form_columns = ['course', 'title', 'video_url']; form_extra_fields = {'course': QuerySelectField(label='الكورس', query_factory=course_query_factory, get_label=get_course_label, allow_blank=False)}
    form_overrides = { 'video_url': FileUploadField }; form_args = {'video_url': {'label': 'ملف الفيديو', 'base_path': file_path, 'namegen': generate_unique_filename, 'allowed_extensions': ('mp4', 'mov', 'avi', 'mkv')}}

class TeacherView(ModelView):
    SUBJECT_CHOICES = [
        ('اللغة العربية', 'اللغة العربية'), ('اللغة الإنجليزية', 'اللغة الإنجليزية'),
        ('التاريخ', 'التاريخ'), ('الرياضيات', 'الرياضيات'), ('الفيزياء', 'الفيزياء'),
        ('الكيمياء', 'الكيمياء'), ('الفلسفة والمنطق', 'الفلسفة والمنطق')
    ]
    form_columns = ['name', 'subjects_taught', 'grades_taught', 'branch_specialization']
    column_list = ['name', 'subjects_taught', 'grades_taught', 'branch_specialization']
    column_labels = {'name': 'اسم المدرس', 'subjects_taught': 'المواد الدراسية', 'grades_taught': 'الصفوف الدراسية', 'branch_specialization': 'تخصص الشعبة'}
    form_overrides = {
        'grades_taught': SelectField,
        'branch_specialization': SelectField,
        'subjects_taught': SelectMultipleField
    }
    form_args = {
        'subjects_taught': {'label': 'المواد التي يدرسها', 'choices': SUBJECT_CHOICES, 'widget': ListWidget(prefix_label=False), 'option_widget': CheckboxInput()},
        'grades_taught': {'label': 'الصفوف الدراسية', 'choices': [('', 'اختر الصف'), ('الصف الأول الثانوي', 'الصف الأول الثانوي'), ('الصف الثاني الثانوي', 'الصف الثاني الثانوي'), ('الصف الثالث الثانوي', 'الصف الثالث الثانوي'), ('جميع المراحل', 'جميع المراحل')]},
        'branch_specialization': {'label': 'تخصص الشعبة', 'choices': [('', 'اختر الشعبة'), ('عام', 'عام'), ('علمي', 'علمي'), ('أدبي', 'أدبي'), ('علمي وأدبي', 'علمي وأدبي')]}
    }
    def on_model_change(self, form, model, is_created):
        if form.subjects_taught.data:
            model.subjects_taught = ', '.join(form.subjects_taught.data)
        super(TeacherView, self).on_model_change(form, model, is_created)
    def on_form_prefill(self, form, id):
        model = self.get_one(id)
        if model and model.subjects_taught:
            form.subjects_taught.data = [s.strip() for s in model.subjects_taught.split(',')]

class CourseView(ModelView):
    # --- مصادر البيانات للفورم ---
    def teacher_query_factory():
        return Teacher.query.all()
    def get_teacher_label(teacher):
        return teacher.name

    # --- أعمدة وعرض ---
    form_columns = ['title', 'description', 'grade', 'teacher', 'subject_name', 'thumbnail', 'is_paid', 'price']
    column_list = ('title', 'grade', 'teacher', 'subject_name', 'is_paid', 'price')
    column_labels = {
        'title': 'عنوان الكورس', 'grade': 'الصف', 'teacher': 'المدرس',
        'subject_name': 'المادة', 'is_paid': 'مدفوع؟', 'price': 'السعر'
    }
    column_filters = ('grade', 'teacher', 'subject_name', 'is_paid')

    # --- ملفات وقيم ثابتة ---
    form_extra_fields = {
        'teacher': QuerySelectField(
            label='المدرس', query_factory=teacher_query_factory,
            get_label=get_teacher_label, allow_blank=False
        )
    }
    form_overrides = {'thumbnail': FileUploadField, 'grade': SelectField, 'subject_name': SelectField}
    form_args = {
        'thumbnail': {
            'label': 'الصورة المصغرة', 'base_path': file_path,
            'namegen': generate_unique_filename, 'allowed_extensions': ('jpg', 'jpeg', 'png')
        },
        'grade': {
            'label': 'الصف الدراسي',
            'choices': [
                ('الصف الأول الثانوي', 'الصف الأول الثانوي'),
                ('الصف الثاني الثانوي', 'الصف الثاني الثانوي'),
                ('الصف الثالث الثانوي', 'الصف الثالث الثانوي')
            ]
        },
        # هنملأ subject_name لاحقًا ديناميك — هنا نخليها فاضية مؤقتًا
        'subject_name': {'label': 'المادة', 'choices': []}
    }

    create_template = 'admin/course_create_custom.html'
    edit_template = 'admin/course_create_custom.html'

    # --- مساعد لتعبئة اختيارات المواد من جدول Subject مع fallback إن الجدول فاضي ---
    @staticmethod
    def _subject_choices():
        subjects = Subject.query.order_by(Subject.name.asc()).all()
        if subjects:
            return [(s.name, s.name) for s in subjects]
        # Fallback لتفادي Not a valid choice لو لسه مفيش Subjects
        return [
            ('اللغة العربية', 'اللغة العربية'), ('اللغة الإنجليزية', 'اللغة الإنجليزية'),
            ('التاريخ', 'التاريخ'), ('الرياضيات', 'الرياضيات'),
            ('الفيزياء', 'الفيزياء'), ('الكيمياء', 'الكيمياء'),
            ('الفلسفة والمنطق', 'الفلسفة والمنطق')
        ]

    # --- نضمن تعبئة choices وقت إنشاء النموذج ---
    def create_form(self):
        form = super(CourseView, self).create_form()
        form.subject_name.choices = self._subject_choices()
        return form

    # --- ونفس الشيء عند التعديل ---
    def edit_form(self, obj):
        form = super(CourseView, self).edit_form(obj)
        form.subject_name.choices = self._subject_choices()
        return form

    # --- وكمان وقت prefill لتفادي Not a valid choice مع قيم قديمة ---
    def on_form_prefill(self, form, id):
        form.subject_name.choices = self._subject_choices()

class VideoWatchView(ModelView):
    def _progress_formatter(view, context, model, name): return f'{model.max_progress}%'
    can_create = False; can_edit = False; can_delete = False; column_list = ('user', 'video', 'watch_count', 'max_progress', 'last_watched')
    column_labels = {'user': 'الطالب', 'video': 'الفيديو', 'watch_count': 'عدد المشاهدات', 'max_progress': 'نسبة المشاهدة', 'last_watched': 'آخر مشاهدة'}; column_formatters = {'max_progress': _progress_formatter}
    column_filters = ('user', 'video', 'last_watched'); column_default_sort = ('last_watched', True)

class PurchaseOrderView(ModelView):
    def _image_formatter(view, context, model, name):
        if not model.receipt_image_url: return ''
        image_url = url_for('uploaded_receipt', filename=model.receipt_image_url)
        return Markup(f'<a href="{image_url}" target="_blank"><img src="{image_url}" width="100"></a>')
    def _action_formatter(view, context, model, name):
        if model.status == 'pending':
            approve_url = url_for('approve_order', order_id=model.id)
            reject_url = url_for('reject_order', order_id=model.id)
            return Markup(f'<a href="{approve_url}" class="btn btn-success btn-xs">قبول</a> <a href="{reject_url}" class="btn btn-danger btn-xs" style="margin-right: 5px;">رفض</a>')
        return ""
    column_formatters = {'receipt_image_url': _image_formatter, 'actions': _action_formatter}
    column_list = ('user', 'course', 'status', 'receipt_image_url', 'timestamp', 'actions')
    column_labels = {'user':'الطالب', 'course':'الكورس المطلوب', 'status':'الحالة', 'receipt_image_url':'صورة الإيصال', 'timestamp':'وقت الطلب', 'actions': 'الإجراء'}; column_filters = ('status', 'course', 'user')
    can_create = False; can_edit = False; can_delete = True

class VideoStatsView(BaseView):
    @expose('/')
    def index(self): return redirect(url_for('video.index_view'))
    @expose('/details/<int:video_id>')
    def details(self, video_id):
        video = db.session.get(Video, video_id)
        if not video: flash('الفيديو غير موجود.', 'error'); return redirect(url_for('video.index_view'))
        watch_logs = VideoWatch.query.filter_by(video_id=video_id).order_by(VideoWatch.last_watched.desc()).all()
        return self.render('admin/video_stats.html', video=video, watch_logs=watch_logs)
    def is_accessible(self): return current_user.is_authenticated
    def is_visible(self): return False

# --- 6. إضافة الواجهات إلى لوحة التحكم ---
admin.add_view(UserView(User, db.session, name='المستخدمون'))
admin.add_view(TeacherView(Teacher, db.session, name='المدرسون'))
admin.add_view(CourseView(Course, db.session, name='الكورسات'))
admin.add_view(VideoView(Video, db.session, name='إدارة الفيديوهات'))
admin.add_view(VideoWatchView(VideoWatch, db.session, name='تفاعل الطلاب'))
admin.add_view(PurchaseOrderView(PurchaseOrder, db.session, name='طلبات الشراء'))
admin.add_view(VideoStatsView(name='إحصائيات الفيديو', endpoint='video_stats'))
admin.add_view(ModelView(Subject, db.session, name='المواد'))  # تمت إضافة إدارة المواد

# --- 7. تعريف دوال الموقع (Routes) ---
@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))

@app.route('/')
def home():
    latest_courses = Course.query.order_by(Course.id.desc()).limit(3).all()
    return render_template('index.html', latest_courses=latest_courses)

@app.route('/register', methods=['GET', 'POST'])
def register():
    if current_user.is_authenticated: return redirect(url_for('home'))
    form_data = {}
    if request.method == 'POST':
        form_data = request.form; full_name = form_data.get('full_name'); phone = form_data.get('phone'); parent_phone = form_data.get('parent_phone'); governorate = form_data.get('governorate'); grade = form_data.get('grade'); branch = form_data.get('branch'); password = form_data.get('password'); confirm_password = form_data.get('confirm_password'); error_found = False
        if len(full_name.strip().split(' ')) < 3: flash('يرجى إدخال الاسم ثلاثيًا على الأقل.', 'error_full_name'); error_found = True
        if User.query.filter_by(phone=phone).first(): flash('رقم الهاتف هذا مسجل بالفعل!', 'error_phone'); error_found = True
        if not re.search(r'[A-Za-z]', password) or not re.search(r'[0-9]', password) or not re.search(r'[^A-Za-z0-9]', password): flash('كلمة المرور يجب أن تحتوي على حروف وأرقام ورمز واحد على الأقل.', 'error_password'); error_found = True
        if password != confirm_password: flash('كلمتا المرور غير متطابقتين!', 'error_confirm_password'); error_found = True
        if not governorate or governorate == "اختر المحافظة": flash('يرجى اختيار المحافظة.', 'error_governorate'); error_found = True
        if not grade or grade == "اختر الصف": flash('يرجى اختيار الصف الدراسي.', 'error_grade'); error_found = True
        if grade in ['الصف الثاني الثانوي', 'الصف الثالث الثانوي'] and not branch: flash('يرجى اختيار الشعبة (علمي أو أدبي).', 'error_branch'); error_found = True
        if error_found: return render_template('register.html', form_data=form_data)
        hashed_password = generate_password_hash(password)
        new_user = User(full_name=full_name, phone=phone, parent_phone=parent_phone, governorate=governorate, grade=grade, branch=branch, password_hash=hashed_password)
        db.session.add(new_user); db.session.commit()
        flash('تم إنشاء حسابك بنجاح! يمكنك الآن تسجيل الدخول.', 'success'); return redirect(url_for('login'))
    return render_template('register.html', form_data={})

@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated: return redirect(url_for('home'))
    if request.method == 'POST':
        phone = request.form.get('phone'); password = request.form.get('password'); remember = True if request.form.get('remember') else False
        user = User.query.filter_by(phone=phone).first()
        if not user or not check_password_hash(user.password_hash, password):
            flash('رقم الهاتف أو كلمة المرور غير صحيحة. يرجى المحاولة مرة أخرى.', 'error'); return redirect(url_for('login'))
        login_user(user, remember=remember); return redirect(url_for('dashboard'))
    return render_template('login.html')

@app.route('/dashboard')
@login_required
def dashboard():
    enrolled_courses = current_user.enrolled_courses
    recommended_courses = Course.query.filter_by(grade=current_user.grade).filter(Course.id.notin_([c.id for c in current_user.enrolled_courses])).limit(3).all()
    return render_template('dashboard.html', courses=enrolled_courses, recommended=recommended_courses)

@app.route('/edit_profile', methods=['GET', 'POST'])
@login_required
def edit_profile():
    if request.method == 'POST':
        new_full_name = request.form.get('full_name'); new_parent_phone = request.form.get('parent_phone')
        if len(new_full_name.strip().split(' ')) < 3:
            flash('يرجى إدخال الاسم ثلاثيًا على الأقل.', 'error'); return redirect(url_for('edit_profile'))
        current_user.full_name = new_full_name; current_user.parent_phone = new_parent_phone
        db.session.commit(); flash('تم تحديث بياناتك بنجاح!', 'success'); return redirect(url_for('dashboard'))
    return render_template('edit_profile.html')

@app.route('/logout')
@login_required
def logout():
    logout_user(); return redirect(url_for('home'))

@app.route('/courses')
@login_required
def list_courses():
    grade_filter = request.args.get('grade', None)
    query = Course.query
    if grade_filter:
        query = query.filter_by(grade=grade_filter)
    all_courses = query.all()
    return render_template('courses.html', courses=all_courses, selected_grade=grade_filter)

@app.route('/course/<int:course_id>')
@login_required
def course_details(course_id):
    course = db.session.get(Course, course_id)
    if not course: return "Course not found", 404
    if not course.is_paid or course in current_user.enrolled_courses:
        return render_template('course_details.html', course=course)
    else:
        return redirect(url_for('purchase_course', course_id=course.id))

@app.route('/enroll/<int:course_id>', methods=['POST'])
@login_required
def enroll(course_id):
    course = db.session.get(Course, course_id)
    if course:
        if course.is_paid:
            existing_order = PurchaseOrder.query.filter_by(user_id=current_user.id, course_id=course.id).filter(PurchaseOrder.status.in_(['pending', 'approved'])).first()
            if existing_order:
                flash('لديك طلب شراء بالفعل لهذا الكورس وهو قيد المراجعة.', 'info')
                return redirect(url_for('list_courses'))
            return redirect(url_for('purchase_course', course_id=course.id))
        if course not in current_user.enrolled_courses:
            current_user.enrolled_courses.append(course); db.session.commit()
            flash(f'لقد اشتركت بنجاح في كورس "{course.title}"!', 'success')
        else:
            flash('أنت مشترك بالفعل في هذا الكورس.', 'info')
    else:
        flash('الكورس غير موجود.', 'error')
    return redirect(url_for('list_courses'))

@app.route('/purchase/<int:course_id>', methods=['GET', 'POST'])
@login_required
def purchase_course(course_id):
    course = db.session.get(Course, course_id)
    if not course or not course.is_paid:
        flash('هذا الكورس غير متاح للشراء.', 'error'); return redirect(url_for('list_courses'))
    existing_order = PurchaseOrder.query.filter_by(user_id=current_user.id, course_id=course.id).filter(PurchaseOrder.status.in_(['pending', 'approved'])).first()
    if existing_order:
        flash('لديك طلب شراء بالفعل لهذا الكورس وهو قيد المراجعة.', 'info')
        return redirect(url_for('list_courses'))
    if request.method == 'POST':
        if 'receipt' not in request.files:
            flash('الرجاء رفع صورة الإيصال.', 'error'); return redirect(request.url)
        file = request.files['receipt']
        if file.filename == '':
            flash('لم يتم تحديد أي ملف.', 'error'); return redirect(request.url)
        if file:
            filename = generate_unique_filename(None, file)
            file.save(os.path.join(app.config['RECEIPT_UPLOAD_FOLDER'], filename))
            new_order = PurchaseOrder(user_id=current_user.id, course_id=course.id, receipt_image_url=filename)
            db.session.add(new_order); db.session.commit()
            flash('تم إرسال طلب الشراء بنجاح. ستتم مراجعته قريبًا.', 'success')
            return redirect(url_for('list_courses'))
    return render_template('purchase_course.html', course=course)

@app.route('/api/teacher_subjects/<int:teacher_id>')
def teacher_subjects(teacher_id):
    teacher = db.session.get(Teacher, teacher_id)
    if teacher and teacher.subjects_taught:
        subjects = [s.strip() for s in teacher.subjects_taught.split(',')]
        return jsonify(subjects)
    return jsonify([])

@app.route('/uploads/<path:filename>')
def uploaded_file(filename):
    return send_from_directory(app.config['UPLOAD_FOLDER'], filename)

@app.route('/uploads/receipts/<path:filename>')
def uploaded_receipt(filename):
    return send_from_directory(app.config['RECEIPT_UPLOAD_FOLDER'], filename)

@app.route('/track_video_watch', methods=['POST'])
@login_required
def track_video_watch():
    data = request.get_json(); video_id = data.get('video_id'); progress = data.get('progress')
    if not video_id: return jsonify({'status': 'error', 'message': 'Missing video_id'}), 400
    watch_log = VideoWatch.query.filter_by(user_id=current_user.id, video_id=video_id).first()
    if not watch_log:
        watch_log = VideoWatch(user_id=current_user.id, video_id=video_id, watch_count=0)
        db.session.add(watch_log)
    if progress is not None and int(progress) == 0:
        watch_log.watch_count += 1
    if progress is not None and int(progress) > watch_log.max_progress:
        watch_log.max_progress = int(progress)
    db.session.commit()
    return jsonify({'status': 'success'})

@app.route('/admin/order/approve/<int:order_id>')
@login_required
def approve_order(order_id):
    order = db.session.get(PurchaseOrder, order_id)
    if order and order.status == 'pending':
        order.status = 'approved'
        if order.course not in order.user.enrolled_courses:
            order.user.enrolled_courses.append(order.course)
        db.session.commit()
        flash(f'تم قبول طلب الطالب {order.user.full_name} بنجاح.', 'success')
    else:
        flash('الطلب غير موجود أو تمت معالجته بالفعل.', 'error')
    return redirect(url_for('purchaseorder.index_view'))

@app.route('/admin/order/reject/<int:order_id>')
@login_required
def reject_order(order_id):
    order = db.session.get(PurchaseOrder, order_id)
    if order and order.status == 'pending':
        order.status = 'rejected'
        db.session.commit()
        flash(f'تم رفض طلب الطالب {order.user.full_name}.', 'info')
    else:
        flash('الطلب غير موجود أو تمت معالجته بالفعل.', 'error')
    return redirect(url_for('purchaseorder.index_view'))

# --- 8. تشغيل الخادم ---
if __name__ == '__main__':
    app.run(debug=True)
