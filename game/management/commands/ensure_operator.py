import os
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = 'Create the one operator account on first start. Never reset an existing password.'

    def handle(self, *args, **options):
        username = os.environ.get('POKER_USERNAME', 'poker').strip()
        password = os.environ.get('POKER_PASSWORD', '')
        User = get_user_model()
        if not username:
            raise CommandError('POKER_USERNAME cannot be empty.')
        existing = User.objects.filter(username=username).first()
        if existing:
            if not existing.is_active or not existing.has_usable_password():
                raise CommandError('Existing operator is disabled or has no usable password.')
            self.stdout.write('Operator account already exists; password unchanged.')
            return
        if not password:
            raise CommandError('Set POKER_PASSWORD in Railway Variables for the first deployment.')
        user = User(username=username)
        try:
            user.full_clean(exclude=['password'])
            validate_password(password, user)
        except ValidationError as exc:
            raise CommandError('Invalid operator credentials: ' + '; '.join(exc.messages)) from None
        user.set_password(password)
        user.save()
        self.stdout.write(self.style.SUCCESS('Operator account created.'))
