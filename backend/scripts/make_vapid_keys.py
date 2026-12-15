"""Makes the Web Push (VAPID) key pair for medicine-time reminders. Free; no account needed.

    .venv/Scripts/python scripts/make_vapid_keys.py

Prints three lines to paste into backend/.env (and the server's settings) yourself. Nothing is saved or sent.
Keep VAPID_PRIVATE_KEY secret; a new pair means every device has to switch reminders on again.
"""
from cryptography.hazmat.primitives import serialization
from py_vapid import Vapid02, b64urlencode


def main() -> None:
    v = Vapid02()
    v.generate_keys()
    private = b64urlencode(v.private_key.private_numbers().private_value.to_bytes(32, "big"))
    public = b64urlencode(v.public_key.public_bytes(serialization.Encoding.X962,
                                                    serialization.PublicFormat.UncompressedPoint))
    print(f"VAPID_PUBLIC_KEY={public}")
    print(f"VAPID_PRIVATE_KEY={private}")
    print("VAPID_SUBJECT=mailto:you@example.org")


if __name__ == "__main__":
    main()
