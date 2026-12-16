"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

from django.conf import settings
from django.contrib.auth.views import LogoutView, PasswordChangeDoneView, PasswordChangeView
from django.urls import path, re_path

from seed.landing.ui_preference import switch_ui
from seed.landing.views import (
    account_activation_sent,
    activate,
    create_account,
    landing_page,
    password_reset,
    password_reset_complete,
    password_reset_done,
    signup,
)

ACCOUNT_LINK_PARAMS = r"(?P<uidb64>[0-9A-Za-z_\-]+)/(?P<token>[0-9A-Za-z]{1,13}-[0-9A-Za-z]{1,32})"

urlpatterns = [
    path("", landing_page, name="landing_page"),
    re_path(r"^switch-ui/(?P<ui>legacy|new)/$", switch_ui, name="switch_ui"),
    path("accounts/login/", landing_page, name="login"),
    path("accounts/logout/", LogoutView.as_view(next_page="two_factor:login"), name="logout"),
    path("accounts/password/reset/", password_reset, name="password_reset"),
    path("accounts/password/reset/done/", password_reset_done, name="password_reset_done"),
    path(
        "accounts/password/reset/complete/",
        password_reset_complete,
        name="password_reset_complete",
    ),
    re_path(rf"^accounts/setup/{ACCOUNT_LINK_PARAMS}/$", signup, name="signup"),
    path("password_change/", PasswordChangeView.as_view(), {"template_name": "landing/password_change_form.html"}, name="password_change"),
    path("password_change/done/", PasswordChangeDoneView.as_view(), {"template_name": "landing/password_change_done.html"}),
]

if settings.INCLUDE_ACCT_REG:
    urlpatterns += [
        path("accounts/create/", create_account, name="create_account"),
        path("account_activation_sent/", account_activation_sent, name="account_activation_sent"),
        re_path(rf"^activate/{ACCOUNT_LINK_PARAMS}/$", activate, name="activate"),
    ]
