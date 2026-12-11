from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True
    dependencies = []
    operations = [migrations.CreateModel(name='Session', fields=[
        ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
        ('name', models.CharField(max_length=100)),
        ('created_at', models.DateTimeField(auto_now_add=True)),
        ('version', models.PositiveIntegerField(default=0)),
        ('state', models.JSONField(default=dict)),
        ('history', models.JSONField(default=list)),
        ('last_receipt', models.JSONField(blank=True, null=True)),
        ('pending_seed', models.CharField(blank=True, default='', max_length=30)),
    ])]
