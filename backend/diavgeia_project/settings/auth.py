"""
Authentication settings.

Contains AUTH_USER_MODEL and password validators.
"""

import os

from api.constants import DEFAULT_AUTH_THROTTLE_RATES

# Custom user model
AUTH_USER_MODEL = "users.CustomUser"

# Authentication backends
# Use custom email-based authentication backend
AUTHENTICATION_BACKENDS = [
    "api.auth_backends.EmailAuthBackend",  # Email-based authentication
    "django.contrib.auth.backends.ModelBackend",  # Fallback to default username authentication
]

# Password policy settings
MIN_PASSWORD_LENGTH = 5

# Auth endpoint throttles: requests/window per IP and per account/token.
AUTH_THROTTLE_RATES = {
    scope: os.getenv(f"AUTH_THROTTLE_{scope.upper()}", default)
    for scope, default in DEFAULT_AUTH_THROTTLE_RATES.items()
}

# Password validation
# https://docs.djangoproject.com/en/5.0/ref/settings/#auth-password-validators

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {
            "min_length": MIN_PASSWORD_LENGTH,
        },
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]
