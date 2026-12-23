"""Tests never touch the real TMS, the real database or real keys."""
import os

os.environ.update(DATABASE_URL="sqlite://", TMS_API_KEY="test", TMS_BASE_URL="http://tms.invalid", STAFF_PASSWORD="test-password",
                  EVAL_HOOKS="1", POLL_TMS="0", GROQ_API_KEY="")
