"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import json
import logging
from urllib import parse
from urllib import request as urllib_request

from axes.handlers.proxy import AxesProxyHandler
from django.conf import settings
from django.contrib import auth
from django.contrib.auth import login
from django.contrib.auth.forms import SetPasswordForm
from django.contrib.auth.tokens import default_token_generator
from django.contrib.sites.shortcuts import get_current_site
from django.forms.forms import NON_FIELD_ERRORS
from django.forms.utils import ErrorList
from django.http import HttpResponseRedirect
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.utils.encoding import force_str
from django.utils.http import urlsafe_base64_decode
from django.utils.translation import gettext as _
from django.views.decorators.csrf import csrf_protect
from django_otp.plugins.otp_email.models import EmailDevice
from django_otp.plugins.otp_static.models import StaticDevice
from django_otp.plugins.otp_totp.models import TOTPDevice
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import serializers
from rest_framework.exceptions import AuthenticationFailed, Throttled
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from rest_framework_simplejwt.views import TokenObtainPairView
from two_factor.views.core import LoginView

from seed.landing.models import SEEDUser
from seed.landing.throttling import AccountEmailRateThrottle, LoginRateThrottle, throttle_posts
from seed.landing.ui_preference import NEW_UI_URL, prefers_legacy_ui
from seed.tasks import invite_new_user_to_seed
from seed.utils.api_schema import AutoSchemaHelper
from seed.utils.two_factor import get_two_factor_device

from .forms import CustomCreateUserForm

logger = logging.getLogger(__name__)


def landing_page(request):
    # The new UI has its own sign-in page
    if not prefers_legacy_ui(request):
        return HttpResponseRedirect(NEW_UI_URL)
    if request.user.is_authenticated:
        return HttpResponseRedirect(settings.LOGIN_REDIRECT_URL)
    else:
        return redirect("two_factor:login")


def password_set(request, uidb64=None, token=None):
    return auth.views.PasswordResetConfirmView.as_view(template_name="landing/password_set.html")(
        request, uidb64=uidb64, token=token, post_reset_redirect=reverse("landing:password_set_complete")
    )


@throttle_posts(AccountEmailRateThrottle)
def password_reset(request):
    return auth.views.PasswordResetView.as_view(template_name="landing/password_reset.html")(
        request,
        subject_template_name="landing/password_reset_subject.txt",
        email_template_name="landing/password_reset_email.html",
        post_reset_redirect=reverse("landing:password_reset_done"),
        from_email=settings.PASSWORD_RESET_EMAIL,
    )


def password_reset_done(request):
    return auth.views.PasswordResetDoneView.as_view(template_name="landing/password_reset_done.html")(request)


def password_reset_confirm(request, uidb64=None, token=None):
    return auth.views.PasswordResetConfirmView.as_view(template_name="landing/password_reset_confirm.html")(
        request, uidb64=uidb64, token=token, set_password_form=SetPasswordForm, success_url=reverse("landing:password_reset_complete")
    )


def password_reset_complete(request):
    return render(request, "landing/password_reset_complete.html", {"debug": settings.DEBUG})


def signup(request, uidb64=None, token=None):
    return auth.views.PasswordResetConfirmView.as_view(template_name="landing/signup.html")(
        request,
        uidb64=uidb64,
        token=token,
        set_password_form=SetPasswordForm,
        post_reset_redirect=reverse("landing:login") + "?setup_complete",
    )


@throttle_posts(AccountEmailRateThrottle)
def create_account(request):
    if request.method == "POST":
        redirect_to = request.POST.get("next", request.GET.get("next", False))
        if not redirect_to:
            redirect_to = reverse("seed:home")
        form = CustomCreateUserForm(request.POST)
        errors = ErrorList()
        if form.is_valid():
            """ Begin reCAPTCHA validation """
            recaptcha_response = request.POST.get("g-recaptcha-response")
            url = "https://www.google.com/recaptcha/api/siteverify"
            values = {"secret": settings.GOOGLE_RECAPTCHA_SECRET_KEY, "response": recaptcha_response}
            data = parse.urlencode(values).encode()
            req = urllib_request.Request(url, data=data)
            response = urllib_request.urlopen(req)  # noqa: S310
            result = json.loads(response.read().decode())
            """ End reCAPTCHA validation """
            if result["success"]:
                user = form.save(commit=False)
                user.username = user.username.lower()
                user.is_active = False
                try:
                    user.save()
                    domain = get_current_site(request).domain
                    invite_new_user_to_seed(domain, user.email, default_token_generator.make_token(user), user.pk, user.email)
                    return redirect("landing:account_activation_sent")
                except Exception as e:
                    logger.error(f"Unexpected error creating new account: {e!s}")
                    errors = form._errors.setdefault(NON_FIELD_ERRORS, errors)
                    errors.append(_("An unexpected error occurred. Please contact the site administrator."))
            else:
                errors = form._errors.setdefault(NON_FIELD_ERRORS, errors)
                errors.append(_("Invalid reCAPTCHA, please try again"))
        else:
            errors = form._errors.setdefault(NON_FIELD_ERRORS, errors)
            errors.append(_("Username and/or password were invalid."))

    else:
        form = CustomCreateUserForm()
    debug = settings.DEBUG
    recaptcha_site_key = settings.GOOGLE_RECAPTCHA_SITE_KEY
    return render(request, "landing/create_account.html", locals())


def account_activation_sent(request):
    return render(request, "landing/account_activation_sent.html", {"debug": settings.DEBUG})


def activate(request, uidb64, token):
    try:
        uid = force_str(urlsafe_base64_decode(uidb64))
        user = SEEDUser.objects.get(pk=uid)
    except (TypeError, ValueError, OverflowError, SEEDUser.DoesNotExist):
        user = None

    if user is not None and default_token_generator.check_token(user, token):
        user.is_active = True
        user.last_login = timezone.now()  # makes the link single-use even without logging in below
        user.save()
        # The new UI has its own sign-in and signing out of it wouldn't end this session
        if prefers_legacy_ui(request):
            # With more than one authentication backend (django-axes), login() needs to be told which one checked the user
            login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        return redirect("landing:landing_page")
    else:
        return render(request, "landing/account_activation_invalid.html", {"debug": settings.DEBUG})


class CustomLoginView(LoginView):
    @method_decorator(csrf_protect)
    def dispatch(self, request, *args, **kwargs):
        if request.method == "POST" and "auth-username" in request.POST:
            request.POST = request.POST.copy()
            request.POST["auth-username"] = request.POST["auth-username"].lower()

        return super().dispatch(request, *args, **kwargs)

    @method_decorator(throttle_posts(LoginRateThrottle))
    def post(self, request, *args, **kwargs):
        response = super().post(request, *args, **kwargs)

        if "resend_email" in request.POST:
            try:
                # Usernames are lowercase emails
                user = SEEDUser.objects.get(username=(request.session.get("user_email") or "").lower())
                device = get_two_factor_device(user)
                if isinstance(device, EmailDevice):
                    device.generate_challenge()  # waits for django-otp's cooldown between emails
            except SEEDUser.DoesNotExist:
                pass
        if response.status_code not in [200, 302]:
            return response
        current_step = request.POST.get("custom_login_view-current_step")
        if current_step == "auth":
            return self.handle_auth(request, response)
        elif current_step == "token":
            return self.handle_token(request, response)
        return response

    def handle_auth(self, request, response):
        user = self.storage.authenticated_user or (request.user if request.user.is_authenticated else None)

        if not user:
            return response  # retry
        # Kept in the (per-browser) session, not the shared cache, which concurrent logins would overwrite
        request.session["user_email"] = user.email

        device = get_two_factor_device(user)

        if device:
            method_2fa = "disabled"
            if isinstance(device, EmailDevice):
                method_2fa = "email"
            if isinstance(device, TOTPDevice):
                method_2fa = "token"

            request.session["method_2fa"] = method_2fa

            return response  # go to token step

        return self.handle_2fa_prompt(response, user)

    def handle_token(self, request, response):
        token = request.POST.get("token-otp_token")
        user = request.user

        if not token or not user.is_authenticated:
            return response  # retry form
        return self.handle_2fa_prompt(response, user)

    def handle_2fa_prompt(self, response, user):
        # django-two-factor-auth will always try to redirect users to its default
        # post-login destination. Keep the redirect aligned with SEED's app home or the page that
        # required signing in (e.g., a Salesforce login's callback, whose URL has its code).
        if getattr(user, "prompt_2fa", False) or not isinstance(response, HttpResponseRedirect):
            user.prompt_2fa = False
            user.save()
        return HttpResponseRedirect(self.get_success_url())

    def get_context_data(self, form, **kwargs):
        context = super().get_context_data(form, **kwargs)
        context.setdefault("other_devices", [])
        context.setdefault("backup_tokens", 0)
        context.setdefault("cancel_url", "")

        # Conditionally show the `Create my Account` button
        context.setdefault("context", {})["self_registration"] = settings.INCLUDE_ACCT_REG

        return context


class TwoFactorTokenObtainPairSerializer(TokenObtainPairSerializer):
    """
    Extends SimpleJWT's TokenObtainPairSerializer to enforce two-factor authentication.

    Flow:
      1. POST {username, password}            -- credentials correct, user has 2FA:
         returns {two_factor_required: true, two_factor_method: 'email'|'token'} (HTTP 200).
         Email devices are triggered automatically so the code is sent immediately.
      2. POST {username, password, otp_token} -- OTP (or backup token) verified:
         returns {access, refresh} (normal JWT response, HTTP 200).

    Users who authenticate via API key never hit this endpoint, so they are unaffected.
    """

    otp_token = serializers.CharField(required=False, default="", allow_blank=True)

    def validate(self, attrs):
        otp_token = "".join((attrs.pop("otp_token", "") or "").split())  # authenticator apps show codes as "123 456"

        # Validate username/password via parent; raises AuthenticationFailed (401) on failure.
        data = super().validate(attrs)

        device = get_two_factor_device(self.user)
        if not device:
            return self._logged_in(data)  # no 2FA configured -- issue tokens normally

        two_factor_method = "email" if isinstance(device, EmailDevice) else "token"

        if not otp_token:
            if isinstance(device, EmailDevice):
                device.generate_challenge()  # generates token and emails it to the user
            # Return a signal dict instead of tokens; the view returns this with HTTP 200.
            return {"two_factor_required": True, "two_factor_method": two_factor_method}

        # Codes are 6 digits, and generated backup tokens are 8 letters and digits. Don't try both devices, since each would count
        # the other's tokens as failed attempts, and those lock the backup tokens for longer each time
        if not otp_token.isdigit() or len(otp_token) >= 8:
            device = StaticDevice.objects.devices_for_user(self.user, confirmed=True).first() or device

        if not device.verify_token(otp_token):
            raise serializers.ValidationError({"otp_token": ["Invalid verification code."]})

        return self._logged_in(data)

    def _logged_in(self, data):
        # Clear django-axes' failed attempts, as logging in with the form does (SimpleJWT doesn't send `user_logged_in`)
        AxesProxyHandler.user_logged_in(sender=type(self), request=self.context["request"], user=self.user)
        return data


@extend_schema_view(
    post=extend_schema(
        responses={
            200: {
                "oneOf": [
                    AutoSchemaHelper.schema_factory({"access": "string", "refresh": "string"}, required=["access", "refresh"]),
                    AutoSchemaHelper.schema_factory(
                        {"two_factor_required": "boolean", "two_factor_method": (("email", "email"), ("token", "token"))},
                        required=["two_factor_required", "two_factor_method"],
                    ),
                ],
            }
        }
    )
)
class TwoFactorTokenObtainPairView(TokenObtainPairView):
    """
    Takes a set of user credentials and returns an access and refresh JSON web token pair.
    If the user has two factor authentication, the first request (without `otp_token`) instead returns
    `two_factor_required` and the method (email devices are sent a code), and the credentials must be
    sent again with the `otp_token`.
    """

    serializer_class = TwoFactorTokenObtainPairSerializer
    throttle_classes = [LoginRateThrottle]

    def post(self, request, *args, **kwargs):
        try:
            return super().post(request, *args, **kwargs)
        except AuthenticationFailed:
            # django-axes flags this DRF request, which its middleware (given Django's request) can't see
            if getattr(request, "axes_locked_out", False):
                raise Throttled(wait=settings.AXES_COOLOFF_TIME.total_seconds(), detail="Too many failed login attempts.") from None
            raise
