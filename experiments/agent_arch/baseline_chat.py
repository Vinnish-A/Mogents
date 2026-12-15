import review_chat
from sessions import scripts, chat
from run import batch, read

if __name__ == "__main__":
    jobs = {k + m: ("P0", m, t, a) for k, t, a in scripts() for m in ("重建", "持续")}
    batch("sessions0", jobs, chat, 16)
    review_chat.data = read("sessions0")
    batch("chat_review0", {k: (k, v[2]) for k, v in jobs.items()}, review_chat.check, 8)
