from app import app, db, User, Teacher, Course, Video, VideoWatch, PurchaseOrder, Subject

print("Starting database initialization...")

# قائمة المواد الأساسية اللي هتضاف تلقائيًا لو الجدول فاضي
seed_subjects = [
    'اللغة العربية',
    'اللغة الإنجليزية',
    'التاريخ',
    'الرياضيات',
    'الفيزياء',
    'الكيمياء',
    'الفلسفة والمنطق'
]

with app.app_context():
    # إنشاء كل الجداول لو مش موجودة
    db.create_all()

    # إضافة المواد لأول مرة لو الجدول فاضي
    if Subject.query.count() == 0:
        print("Seeding subjects...")
        for name in seed_subjects:
            db.session.add(Subject(name=name))
        db.session.commit()
        print("Subjects seeded.")

print("Database and all tables initialized successfully!")
