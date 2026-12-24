"""Rotate user API keys and print each new raw key once.

The database only stores a SHA-256 hash and a short display prefix, so a key
cannot be recovered later. Store the printed value immediately.
"""

from django.core.management.base import BaseCommand, CommandError

from users.models import CustomUser


class Command(BaseCommand):
    help = "Rotate API keys for usernames, or every user with an existing key"

    def add_arguments(self, parser):
        parser.add_argument(
            "usernames",
            nargs="*",
            type=str,
            help="Usernames whose API keys should be rotated",
        )
        parser.add_argument(
            "--all",
            action="store_true",
            help="Rotate keys for every user that currently has an API key",
        )

    def handle(self, *args, **options):
        usernames = options["usernames"]
        rotate_all = options["all"]

        if rotate_all and usernames:
            raise CommandError("Pass usernames or --all, not both.")
        if rotate_all:
            users = CustomUser.objects.exclude(api_key_hash__isnull=True).exclude(
                api_key_hash=""
            )
        elif usernames:
            users = CustomUser.objects.filter(username__in=usernames)
            found = set(users.values_list("username", flat=True))
            missing = sorted(set(usernames) - found)
            if missing:
                raise CommandError(f"Unknown user(s): {', '.join(missing)}")
        else:
            raise CommandError("Pass at least one username or --all.")

        rows = list(users)
        if not rows:
            self.stdout.write(self.style.WARNING("No users with API keys to rotate."))
            return

        for user in rows:
            raw_key = user.rotate_api_key()
            self.stdout.write(self.style.SUCCESS(f"{user.username}: {raw_key}"))
        self.stdout.write(
            self.style.WARNING(
                "Store these keys now; they cannot be recovered or shown again."
            )
        )
