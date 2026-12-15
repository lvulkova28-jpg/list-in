"""Sign-up, login, e-mail code, password reset, subscription and admin pages (online service only)."""
from __future__ import annotations

import os
import time

from flask import Blueprint, abort, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

import accounts as A
import billing

bp = Blueprint("auth", __name__)


def _base_url() -> str:
    return (os.environ.get("LISTIN_BASE_URL") or request.url_root).rstrip("/") + "/"


def _safe_next(nxt: str | None) -> str:
    return nxt if nxt and nxt.startswith("/") and not nxt.startswith("//") else "/"


def _login(user):
    session.clear()
    session["uid"] = user["id"]
    session.permanent = True
    A.update_user(user["id"], last_login=time.time())


# ------------------------------------------------------------------ sign up / log in
@bp.route("/signup", methods=["GET", "POST"])
def signup():
    err, form = "", {}
    if request.method == "POST":
        form = request.form
        email = A.norm_email(form.get("email"))
        pw = form.get("password") or ""
        err = A.check_company_email(email)
        if not err and len(pw) < 8:
            err = "Паролата трябва да е поне 8 знака."
        if not err and form.get("terms") != "on":
            err = "Моля, приемете Общите условия и Политиката за поверителност."
        if not err:
            existing = A.user_by_email(email)
            if existing and existing["verified"]:
                err = "Вече има профил с този имейл. Влезте или сменете паролата си."
            elif existing:  # registered but never confirmed: let them start again
                A.update_user(existing["id"], pw_hash=generate_password_hash(pw))
                user = A.get_user(existing["id"])
            else:
                user = A.create_user(email, generate_password_hash(pw))
            if not err:
                _login(user)
                A.send_code(user, "verify")
                return redirect(url_for("auth.verify"))
    return render_template("signup.html", err=err, form=form)


@bp.route("/login", methods=["GET", "POST"])
def login_page():
    err = ""
    if request.method == "POST":
        owner = A.owner_login(request.form.get("email"), request.form.get("password"))
        if owner:
            _login(owner)
            return redirect(_safe_next(request.args.get("next")))
        user = A.user_by_email(request.form.get("email"))
        if user and user["id"] != A.ADMIN_ID and check_password_hash(user["pw_hash"], request.form.get("password") or ""):
            _login(user)
            if not user["verified"]:
                A.send_code(user, "verify")
                return redirect(url_for("auth.verify"))
            return redirect(_safe_next(request.args.get("next")))
        time.sleep(0.6)
        err = "Грешен имейл или парола."
    return render_template("login.html", err=err, multi=True)


@bp.route("/logout", methods=["GET", "POST"])
def logout():
    session.clear()
    return redirect(url_for("auth.login_page"))


@bp.route("/verify", methods=["GET", "POST"])
def verify():
    user = g.get("user")
    if not user:
        return redirect(url_for("auth.login_page"))
    if user["verified"]:
        return redirect("/")
    err, info = "", ""
    if request.method == "POST":
        if request.form.get("resend"):
            A.send_code(user, "verify")
            info = "Изпратихме нов код."
        else:
            err = A.check_code(user, "verify", request.form.get("code"))
            if not err:
                A.update_user(user["id"], verified=1)
                return redirect(url_for("profile_page", first=1))
    return render_template("verify.html", email=user["email"], err=err, info=info)


@bp.route("/forgot", methods=["GET", "POST"])
def forgot():
    sent = False
    if request.method == "POST":
        user = A.user_by_email(request.form.get("email"))
        if user:
            A.send_code(user, "reset")
        session["reset_email"] = A.norm_email(request.form.get("email"))
        sent = True  # same answer whether or not the e-mail exists
        return redirect(url_for("auth.reset"))
    return render_template("forgot.html", sent=sent)


@bp.route("/reset", methods=["GET", "POST"])
def reset():
    email = session.get("reset_email", "")
    err = ""
    if request.method == "POST":
        user = A.user_by_email(email)
        pw = request.form.get("password") or ""
        if not user:
            err = "Грешен код. Опитайте пак."
        elif len(pw) < 8:
            err = "Паролата трябва да е поне 8 знака."
        else:
            err = A.check_code(user, "reset", request.form.get("code"))
        if not err:
            # the code reached their inbox, so the e-mail is confirmed too
            A.update_user(user["id"], pw_hash=generate_password_hash(pw), verified=1)
            _login(A.get_user(user["id"]))
            return redirect("/")
    return render_template("reset.html", email=email, err=err)


# ------------------------------------------------------------------ subscription
@bp.route("/subscribe")
def subscribe():
    return render_template("subscribe.html", ready=billing.configured(), user=g.user,
                           subscribed=A.is_subscribed(g.user), err=request.args.get("err"))


@bp.route("/billing/checkout", methods=["POST"])
def checkout():
    if not billing.configured():
        return redirect(url_for("auth.subscribe"))
    try:
        return redirect(billing.checkout_url(g.user, _base_url()), code=303)
    except Exception as e:
        bp_log(e)
        return redirect(url_for("auth.subscribe", err="Плащането не можа да започне. Опитайте пак след малко."))


@bp.route("/billing/success")
def billing_success():
    sid = request.args.get("session_id", "")
    if sid and billing.configured():
        try:
            billing.sync_checkout(sid)
        except Exception as e:
            bp_log(e)
    return render_template("subscribed.html")


@bp.route("/billing/portal", methods=["POST"])
def billing_portal():
    if not (billing.configured() and g.user.get("stripe_customer")):
        return redirect(url_for("auth.account"))
    return redirect(billing.portal_url(g.user, _base_url()), code=303)


@bp.route("/stripe/webhook", methods=["POST"])
def stripe_webhook():
    if not billing.configured():
        abort(404)
    return ("", billing.handle_webhook(request.get_data(), request.headers.get("Stripe-Signature", "")))


@bp.route("/account")
def account():
    u = g.user
    return render_template("account.html", user=u, subscribed=A.is_subscribed(u), free_left=A.free_left(u),
                           used=A.brochures_used(u), ready=billing.configured())


# ------------------------------------------------------------------ admin + legal
@bp.route("/admin")
def admin():
    if not A.is_admin(g.user):
        abort(404)
    users = A.all_users()
    paying = sum(1 for u in users if (u.get("sub_status") or "") in ("active", "trialing"))
    return render_template("admin.html", users=users, paying=paying, now=time.time())


@bp.route("/terms")
def terms():
    return render_template("legal.html", kind="terms")


@bp.route("/privacy")
def privacy():
    return render_template("legal.html", kind="privacy")


def bp_log(e):
    import logging
    logging.getLogger("list-in").exception("billing error: %s", e)
