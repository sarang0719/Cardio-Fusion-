import os

# Demo accounts are seeded only in demo mode; the tests rely on them.
os.environ.setdefault('CARDIOFUSION_DEMO', '1')
