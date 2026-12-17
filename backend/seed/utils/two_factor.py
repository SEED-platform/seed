"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import base64
import io

import qrcode
from django_otp import devices_for_user
from django_otp.plugins.otp_static.models import StaticDevice


def get_two_factor_device(user):
    """
    Return the device that the user signs in with (their authenticator app or email), or None without two-factor authentication.
    `devices_for_user` lists backup tokens (a StaticDevice) first, so those are only returned when there is nothing else.
    """
    devices = list(devices_for_user(user))
    return min(devices, key=lambda device: isinstance(device, StaticDevice), default=None)


def generate_qr_code(otp_url):
    qr = qrcode.QRCode(
        version=1,
        error_correction=qrcode.constants.ERROR_CORRECT_L,
        box_size=10,
        border=4,
    )
    qr.add_data(otp_url)
    qr.make(fit=True)

    img = qr.make_image(fill_color="black", back_color="white")

    buffer = io.BytesIO()
    img.save(buffer, format="PNG")
    buffer.seek(0)
    img_base64 = base64.b64encode(buffer.getvalue()).decode("utf-8")
    return img_base64
