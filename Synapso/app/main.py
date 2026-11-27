import csv
import io
import json
import os
import shutil
from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.templating import Jinja2Templates
from itsdangerous import BadSignature, URLSafeTimedSerializer

from app.database import (
    DB_PATH,
    get_connection,
    get_config_dict,
    hash_password,
    init_db,
    log_audit,
    verify_password,
)
from app.models import (
    AdminResetCredentialsRequest,
    AppointmentCreate,
    AppointmentUpdate,
    CashflowExpenseCreate,
    IntegrationConfigUpdate,
    InvoiceCreate,
    LoginRequest,
    PasswordChangeRequest,
    PatientCreate,
    PatientUpdate,
    ProjectTicketCreate,
    ProjectTicketUpdate,
    ServiceCreate,
    ServiceUpdate,
    SoapRecordCreate,
    StaffCreate,
    StaffUpdate,
    SupplyItemCreate,
    WaitlistCreate,
)

SECRET_KEY = os.environ.get("SECRET_KEY", "cambia-questa-chiave-segreta-in-produzione-2026")
COOKIE_NAME = "agendaosteo_session"
serializer = URLSafeTimedSerializer(SECRET_KEY)

app = FastAPI(title="AgendaOsteo - Gestionale Studio Osteopatico")
templates = Jinja2Templates(directory="app/templates")


@app.on_event("startup")
def on_startup() -> None:
    init_db()


def create_session_token(user_row: Dict[str, Any]) -> str:
    payload = {
        "user_id": user_row["id"],
        "role": user_row["role"],
        "email": user_row["email"],
        "nome": user_row["nome"],
        "cognome": user_row["cognome"],
        "cf_id": user_row["codice_fiscale_id"] or "",
    }
    return serializer.dumps(payload)


def get_current_user(request: Request) -> Optional[Dict[str, Any]]:
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return None
    try:
        data = serializer.loads(token, max_age=60 * 60 * 12)
        conn = get_connection()
        row = conn.execute("SELECT * FROM users WHERE id = ? AND attivo = 1", (data["user_id"],)).fetchone()
        conn.close()
        if not row:
            return None
        return dict(row)
    except BadSignature:
        return None


def require_user(request: Request) -> Dict[str, Any]:
    user = get_current_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="Autenticazione richiesta")
    return user


def require_roles(allowed_roles: List[str]):
    def _checker(user: Dict[str, Any] = Depends(require_user)) -> Dict[str, Any]:
        if user["role"] not in allowed_roles:
            raise HTTPException(status_code=403, detail="Permessi insufficienti per questo ruolo")
        return user
    return _checker


def render_page(
    request: Request,
    template_name: str,
    active_nav: str,
    extra: Optional[Dict[str, Any]] = None,
) -> HTMLResponse:
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    ctx: Dict[str, Any] = {
        "user": user,
        "active_nav": active_nav,
    }
    if extra:
        ctx.update(extra)
    return templates.TemplateResponse(request, template_name, ctx)


# ==================== PAGINE HTML ====================

@app.get("/", response_class=HTMLResponse)
def root(request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    return RedirectResponse(url="/dashboard", status_code=302)


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    user = get_current_user(request)
    if user:
        return RedirectResponse(url="/dashboard", status_code=302)
    return templates.TemplateResponse(request, "login.html")


@app.get("/dashboard", response_class=HTMLResponse)
def dashboard_page(request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)

    conn = get_connection()
    today_str = datetime.now().strftime("%Y-%m-%d")
    month_prefix = datetime.now().strftime("%Y-%m")

    today_appts = conn.execute(
        """SELECT a.*, p.nome AS p_nome, p.cognome AS p_cognome, p.consenso_privacy,
                  u.nome AS o_nome, u.cognome AS o_cognome, s.nome AS s_nome, s.tariffa
           FROM appointments a
           JOIN patients p ON a.patient_cf = p.codice_fiscale
           JOIN users u ON a.osteopath_id = u.id
           JOIN services s ON a.service_id = s.id
           WHERE a.start_datetime LIKE ?
           ORDER BY a.start_datetime ASC""",
        (f"{today_str}%",),
    ).fetchall()

    waiting_count = sum(1 for a in today_appts if a["status"] == "In sala d'attesa")
    my_month_completed = 0
    if user["role"] == "Osteopata":
        my_month_completed = conn.execute(
            """SELECT COUNT(*) FROM appointments
               WHERE osteopath_id = ? AND status = 'Completato' AND start_datetime LIKE ?""",
            (user["id"], f"{month_prefix}%"),
        ).fetchone()[0]

    total_patients = conn.execute("SELECT COUNT(*) FROM patients").fetchone()[0]
    pending_supplies = conn.execute("SELECT COUNT(*) FROM supply_cart WHERE status = 'In attesa approvazione'").fetchone()[0]

    finance_summary = None
    if user["role"] in ("Admin", "Programmatore"):
        entrate = conn.execute("SELECT COALESCE(SUM(importo), 0) FROM cashflow_entries WHERE tipo = 'Entrata'").fetchone()[0]
        uscite = conn.execute("SELECT COALESCE(SUM(importo), 0) FROM cashflow_entries WHERE tipo = 'Uscita'").fetchone()[0]
        finance_summary = {
            "entrate": round(float(entrate), 2),
            "uscite": round(float(uscite), 2),
            "saldo": round(float(entrate - uscite), 2),
        }

    conn.close()
    return render_page(
        request,
        "dashboard.html",
        "dashboard",
        {
            "today_str": today_str,
            "today_appts": [dict(r) for r in today_appts],
            "waiting_count": waiting_count,
            "my_month_completed": my_month_completed,
            "total_patients": total_patients,
            "pending_supplies": pending_supplies,
            "finance_summary": finance_summary,
        },
    )


@app.get("/agenda", response_class=HTMLResponse)
def agenda_page(request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    conn = get_connection()
    osteopaths = [dict(r) for r in conn.execute("SELECT id, nome, cognome, specializzazione FROM users WHERE role = 'Osteopata' AND attivo = 1").fetchall()]
    patients = [dict(r) for r in conn.execute("SELECT codice_fiscale, nome, cognome, stato, consenso_privacy, telefono_prefisso, telefono_numero, email FROM patients ORDER BY cognome, nome").fetchall()]
    services = [dict(r) for r in conn.execute("SELECT * FROM services WHERE attivo = 1 ORDER BY nome").fetchall()]
    waitlist = [
        dict(r)
        for r in conn.execute(
            """SELECT w.*, p.nome AS p_nome, p.cognome AS p_cognome, p.consenso_privacy, p.telefono_prefisso, p.telefono_numero,
                      u.nome AS o_nome, u.cognome AS o_cognome
               FROM waitlist w
               JOIN patients p ON w.patient_cf = p.codice_fiscale
               LEFT JOIN users u ON w.preferred_osteopath_id = u.id
               ORDER BY w.id DESC"""
        ).fetchall()
    ]
    conn.close()
    return render_page(
        request,
        "agenda.html",
        "agenda",
        {
            "osteopaths": osteopaths,
            "patients": patients,
            "services": services,
            "waitlist": waitlist,
        },
    )


@app.get("/pazienti", response_class=HTMLResponse)
def patients_page(request: Request):
    return render_page(request, "patients.html", "pazienti")


@app.get("/cartelle-cliniche", response_class=HTMLResponse)
def soap_page(request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    if user["role"] not in ("Osteopata", "Admin", "Programmatore"):
        raise HTTPException(status_code=403, detail="Accesso alle cartelle cliniche riservato a Osteopata, Admin e Programmatore")
    conn = get_connection()
    patients = [dict(r) for r in conn.execute("SELECT codice_fiscale, nome, cognome, data_nascita FROM patients ORDER BY cognome, nome").fetchall()]
    conn.close()
    return render_page(request, "soap_records.html", "cartelle", {"patients": patients})


@app.get("/listino", response_class=HTMLResponse)
def services_page(request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    if user["role"] not in ("Admin", "Segreteria", "Programmatore"):
        raise HTTPException(status_code=403, detail="Accesso al listino non consentito per questo ruolo")
    return render_page(request, "services.html", "listino")


@app.get("/fatturazione", response_class=HTMLResponse)
def billing_page(request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    if user["role"] not in ("Admin", "Segreteria", "Programmatore"):
        raise HTTPException(status_code=403, detail="Accesso alla fatturazione riservato ad Admin, Segreteria e Programmatore")
    conn = get_connection()
    patients = [dict(r) for r in conn.execute("SELECT codice_fiscale, nome, cognome, indirizzo_comune, indirizzo_provincia FROM patients ORDER BY cognome, nome").fetchall()]
    osteopaths = [dict(r) for r in conn.execute("SELECT id, nome, cognome, codice_fiscale_id FROM users WHERE role = 'Osteopata' AND attivo = 1").fetchall()]
    services = [dict(r) for r in conn.execute("SELECT * FROM services WHERE attivo = 1 ORDER BY nome").fetchall()]
    conn.close()
    return render_page(
        request,
        "billing.html",
        "fatturazione",
        {"patients": patients, "osteopaths": osteopaths, "services": services},
    )


@app.get("/flusso-monetario", response_class=HTMLResponse)
def cashflow_page(request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    if user["role"] not in ("Admin", "Programmatore"):
        raise HTTPException(status_code=403, detail="Sezione riservata esclusivamente ad Admin e Programmatore")
    return render_page(request, "cashflow.html", "flusso")


@app.get("/carrello-forniture", response_class=HTMLResponse)
def supplies_page(request: Request):
    return render_page(request, "supplies.html", "forniture")


@app.get("/personale", response_class=HTMLResponse)
def staff_page(request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    if user["role"] not in ("Admin", "Programmatore"):
        raise HTTPException(status_code=403, detail="Gestione personale riservata ad Admin e Programmatore")
    return render_page(request, "staff.html", "personale")


@app.get("/area-programmatore", response_class=HTMLResponse)
def dev_area_page(request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    if user["role"] != "Programmatore":
        raise HTTPException(status_code=403, detail="Area riservata al ruolo Programmatore")
    conn = get_connection()
    all_users = [dict(r) for r in conn.execute("SELECT id, nome, cognome, email, codice_fiscale_id, role, attivo FROM users ORDER BY id").fetchall()]
    conn.close()
    return render_page(request, "dev_area.html", "programmatore", {"all_users": all_users})


# ==================== AUTH & ACCOUNT ====================

@app.post("/api/auth/login")
def api_login(payload: LoginRequest):
    conn = get_connection()
    email_clean = payload.email.strip().lower()
    row = conn.execute("SELECT * FROM users WHERE LOWER(email) = ? AND role = ? AND attivo = 1", (email_clean, payload.role)).fetchone()
    if not row:
        log_audit(conn, email_clean, payload.role, "LOGIN_FAILED", "auth", "Utente non trovato o ruolo errato")
        conn.commit()
        conn.close()
        raise HTTPException(status_code=401, detail="Credenziali non valide o ruolo non corrispondente.")

    if payload.role == "Osteopata":
        cf_clean = (payload.cf_id or "").strip().upper()
        if not cf_clean or cf_clean != (row["codice_fiscale_id"] or "").upper():
            log_audit(conn, email_clean, payload.role, "LOGIN_FAILED", "auth", "Codice Fiscale / ID non corrispondente")
            conn.commit()
            conn.close()
            raise HTTPException(status_code=401, detail="Per il Personale / Osteopata sono obbligatori Codice Fiscale/ID, Email e Password.")

    if not verify_password(payload.password, row["password_hash"]):
        log_audit(conn, email_clean, payload.role, "LOGIN_FAILED", "auth", "Password errata")
        conn.commit()
        conn.close()
        raise HTTPException(status_code=401, detail="Password non corretta.")

    user_dict = dict(row)
    log_audit(conn, user_dict["email"], user_dict["role"], "LOGIN_SUCCESS", "auth", "Accesso eseguito")
    conn.commit()
    conn.close()

    token = create_session_token(user_dict)
    resp = JSONResponse({"ok": True, "redirect": "/dashboard", "user": {"nome": user_dict["nome"], "role": user_dict["role"]}})
    resp.set_cookie(COOKIE_NAME, token, httponly=True, samesite="lax", max_age=60 * 60 * 12)
    return resp


@app.post("/api/auth/logout")
def api_logout(request: Request):
    user = get_current_user(request)
    if user:
        conn = get_connection()
        log_audit(conn, user["email"], user["role"], "LOGOUT", "auth", "Disconnessione")
        conn.commit()
        conn.close()
    resp = JSONResponse({"ok": True, "redirect": "/login"})
    resp.delete_cookie(COOKIE_NAME)
    return resp


@app.post("/api/account/update-credentials")
def api_update_own_credentials(payload: PasswordChangeRequest, user: Dict[str, Any] = Depends(require_user)):
    conn = get_connection()
    row = conn.execute("SELECT * FROM users WHERE id = ?", (user["id"],)).fetchone()
    if not row or not verify_password(payload.current_password, row["password_hash"]):
        conn.close()
        raise HTTPException(status_code=400, detail="La password attuale non è corretta.")

    new_hash = hash_password(payload.new_password)
    new_email = row["email"]
    if payload.new_email:
        if row["role"] == "Osteopata":
            conn.close()
            raise HTTPException(status_code=403, detail="L'Osteopata può modificare solo la propria password; Email e CF/ID sono gestiti dall'Admin.")
        new_email = payload.new_email.strip().lower()

    conn.execute("UPDATE users SET email = ?, password_hash = ? WHERE id = ?", (new_email, new_hash, user["id"]))
    log_audit(conn, row["email"], row["role"], "ACCOUNT_UPDATE", f"user:{user['id']}", f"Aggiornate credenziali (email={new_email})")
    conn.commit()
    conn.close()
    return {"ok": True, "message": "Credenziali aggiornate con successo."}


# ==================== AGENDA & ACCETTAZIONE ====================

@app.get("/api/appointments")
def api_list_appointments(
    date: Optional[str] = None,
    osteopath_id: Optional[int] = None,
    room: Optional[str] = None,
    user: Dict[str, Any] = Depends(require_user),
):
    conn = get_connection()
    query = """SELECT a.*, p.nome AS patient_nome, p.cognome AS patient_cognome, p.consenso_privacy,
                     p.telefono_prefisso, p.telefono_numero, p.email AS patient_email, p.stato AS patient_stato,
                     u.nome AS osteopath_nome, u.cognome AS osteopath_cognome,
                     s.nome AS service_nome, s.durata_minuti, s.tariffa
              FROM appointments a
              JOIN patients p ON a.patient_cf = p.codice_fiscale
              JOIN users u ON a.osteopath_id = u.id
              JOIN services s ON a.service_id = s.id
              WHERE 1=1"""
    params: List[Any] = []

    if user["role"] == "Osteopata":
        query += " AND a.osteopath_id = ?"
        params.append(user["id"])
    elif osteopath_id:
        query += " AND a.osteopath_id = ?"
        params.append(osteopath_id)

    if date:
        query += " AND a.start_datetime LIKE ?"
        params.append(f"{date}%")

    if room and room != "Tutte":
        query += " AND a.room = ?"
        params.append(room)

    query += " ORDER BY a.start_datetime ASC"
    rows = [dict(r) for r in conn.execute(query, params).fetchall()]
    conn.close()
    return rows


@app.post("/api/appointments")
def api_create_appointment(payload: AppointmentCreate, user: Dict[str, Any] = Depends(require_user)):
    conn = get_connection()
    target_ost_id = user["id"] if user["role"] == "Osteopata" else payload.osteopath_id

    patient = conn.execute("SELECT * FROM patients WHERE codice_fiscale = ?", (payload.patient_cf.strip().upper(),)).fetchone()
    if not patient:
        conn.close()
        raise HTTPException(status_code=404, detail="Paziente non trovato.")

    overlap = conn.execute(
        """SELECT id FROM appointments
           WHERE (osteopath_id = ? OR room = ?)
             AND status != 'Assente'
             AND NOT (end_datetime <= ? OR start_datetime >= ?)""",
        (target_ost_id, payload.room, payload.start_datetime, payload.end_datetime),
    ).fetchone()
    if overlap:
        conn.close()
        raise HTTPException(status_code=409, detail="Sovrapposizione rilevata sull'agenda dell'osteopata o sulla sala/lettino selezionato.")

    cur = conn.execute(
        """INSERT INTO appointments (patient_cf, osteopath_id, service_id, room, start_datetime, end_datetime, status, notes)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            patient["codice_fiscale"],
            target_ost_id,
            payload.service_id,
            payload.room,
            payload.start_datetime,
            payload.end_datetime,
            payload.status,
            payload.notes,
        ),
    )
    log_audit(conn, user["email"], user["role"], "APPOINTMENT_CREATE", f"appt:{cur.lastrowid}", f"Paziente {patient['codice_fiscale']} alle {payload.start_datetime}")
    conn.commit()
    conn.close()
    return {"ok": True, "id": cur.lastrowid}


@app.patch("/api/appointments/{appt_id}")
def api_update_appointment(appt_id: int, payload: AppointmentUpdate, user: Dict[str, Any] = Depends(require_user)):
    conn = get_connection()
    appt = conn.execute("SELECT * FROM appointments WHERE id = ?", (appt_id,)).fetchone()
    if not appt:
        conn.close()
        raise HTTPException(status_code=404, detail="Appuntamento non trovato.")

    if user["role"] == "Osteopata" and appt["osteopath_id"] != user["id"]:
        conn.close()
        raise HTTPException(status_code=403, detail="Puoi modificare solo i tuoi appuntamenti.")

    updates = []
    params: List[Any] = []
    for field in ["osteopath_id", "room", "start_datetime", "end_datetime", "service_id", "status", "notes"]:
        val = getattr(payload, field)
        if val is not None:
            if field == "osteopath_id" and user["role"] == "Osteopata":
                continue
            updates.append(f"{field} = ?")
            params.append(val)

    if updates:
        params.append(appt_id)
        conn.execute(f"UPDATE appointments SET {', '.join(updates)} WHERE id = ?", params)
        log_audit(conn, user["email"], user["role"], "APPOINTMENT_UPDATE", f"appt:{appt_id}", json.dumps(payload.dict(exclude_none=True)))
        conn.commit()
    conn.close()
    return {"ok": True}


@app.delete("/api/appointments/{appt_id}")
def api_delete_appointment(appt_id: int, user: Dict[str, Any] = Depends(require_user)):
    conn = get_connection()
    appt = conn.execute("SELECT * FROM appointments WHERE id = ?", (appt_id,)).fetchone()
    if not appt:
        conn.close()
        raise HTTPException(status_code=404, detail="Appuntamento non trovato.")
    if user["role"] == "Osteopata" and appt["osteopath_id"] != user["id"]:
        conn.close()
        raise HTTPException(status_code=403, detail="Non puoi cancellare appuntamenti di altri colleghi.")
    conn.execute("DELETE FROM appointments WHERE id = ?", (appt_id,))
    log_audit(conn, user["email"], user["role"], "APPOINTMENT_DELETE", f"appt:{appt_id}", "")
    conn.commit()
    conn.close()
    return {"ok": True}


@app.post("/api/appointments/{appt_id}/remind")
def api_send_reminder(appt_id: int, channel: str = "WhatsApp", user: Dict[str, Any] = Depends(require_user)):
    conn = get_connection()
    row = conn.execute(
        """SELECT a.*, p.consenso_privacy, p.nome, p.cognome, p.telefono_prefisso, p.telefono_numero, p.email
           FROM appointments a JOIN patients p ON a.patient_cf = p.codice_fiscale
           WHERE a.id = ?""",
        (appt_id,),
    ).fetchone()
    if not row:
        conn.close()
        raise HTTPException(status_code=404, detail="Appuntamento non trovato.")
    if not row["consenso_privacy"]:
        log_audit(conn, user["email"], user["role"], "REMINDER_BLOCKED", f"appt:{appt_id}", f"Consenso privacy FALSE per {row['patient_cf']}")
        conn.commit()
        conn.close()
        raise HTTPException(status_code=400, detail="Invio bloccato: il paziente non ha espresso il consenso privacy (consenso_privacy = false).")

    now_s = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn.execute("UPDATE appointments SET reminder_sent_at = ? WHERE id = ?", (now_s, appt_id))
    log_audit(conn, user["email"], user["role"], "REMINDER_SENT", f"appt:{appt_id}", f"Canale {channel} a {row['nome']} {row['cognome']}")
    conn.commit()
    conn.close()
    return {"ok": True, "message": f"Promemoria {channel} inviato a {row['nome']} {row['cognome']}."}


@app.post("/api/waitlist")
def api_add_waitlist(payload: WaitlistCreate, user: Dict[str, Any] = Depends(require_user)):
    conn = get_connection()
    cf = payload.patient_cf.strip().upper()
    if not conn.execute("SELECT 1 FROM patients WHERE codice_fiscale = ?", (cf,)).fetchone():
        conn.close()
        raise HTTPException(status_code=404, detail="Paziente non trovato.")
    now_s = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cur = conn.execute(
        "INSERT INTO waitlist (patient_cf, preferred_osteopath_id, preferred_time_window, notes, created_at) VALUES (?, ?, ?, ?, ?)",
        (cf, payload.preferred_osteopath_id, payload.preferred_time_window, payload.notes, now_s),
    )
    log_audit(conn, user["email"], user["role"], "WAITLIST_ADD", f"waitlist:{cur.lastrowid}", f"Paziente {cf}")
    conn.commit()
    conn.close()
    return {"ok": True, "id": cur.lastrowid}


@app.delete("/api/waitlist/{item_id}")
def api_delete_waitlist(item_id: int, user: Dict[str, Any] = Depends(require_user)):
    conn = get_connection()
    conn.execute("DELETE FROM waitlist WHERE id = ?", (item_id,))
    conn.commit()
    conn.close()
    return {"ok": True}


# ==================== PAZIENTI ====================

@app.get("/api/patients")
def api_list_patients(q: Optional[str] = None, user: Dict[str, Any] = Depends(require_user)):
    conn = get_connection()
    if q:
        like = f"%{q.strip()}%"
        rows = conn.execute(
            """SELECT * FROM patients
               WHERE codice_fiscale LIKE ? OR nome LIKE ? OR cognome LIKE ? OR email LIKE ?
               ORDER BY cognome, nome""",
            (like, like, like, like),
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM patients ORDER BY cognome, nome").fetchall()
    conn.close()
    return [dict(r) for r in rows]


@app.post("/api/patients")
def api_create_patient(payload: PatientCreate, user: Dict[str, Any] = Depends(require_user)):
    if user["role"] not in ("Admin", "Segreteria", "Programmatore"):
        raise HTTPException(status_code=403, detail="Operazione non consentita per il ruolo corrente.")
    cf = payload.codice_fiscale.strip().upper()
    if len(cf) < 11:
        raise HTTPException(status_code=400, detail="Codice Fiscale non valido.")
    conn = get_connection()
    if conn.execute("SELECT 1 FROM patients WHERE codice_fiscale = ?", (cf,)).fetchone():
        conn.close()
        raise HTTPException(status_code=409, detail="Esiste già un paziente con questo Codice Fiscale (PK).")

    reg_date = datetime.now().strftime("%Y-%m-%d")
    conn.execute(
        """INSERT INTO patients
           (codice_fiscale, nome, cognome, indirizzo_via, indirizzo_civico, indirizzo_cap, indirizzo_comune, indirizzo_provincia,
            email, telefono_prefisso, telefono_numero, data_nascita, data_registrazione, stato, consenso_privacy)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            cf,
            payload.nome.strip(),
            payload.cognome.strip(),
            payload.indirizzo_via.strip(),
            payload.indirizzo_civico.strip(),
            payload.indirizzo_cap.strip(),
            payload.indirizzo_comune.strip(),
            payload.indirizzo_provincia.strip().upper(),
            payload.email.strip(),
            payload.telefono_prefisso.strip() or "+39",
            payload.telefono_numero.strip(),
            payload.data_nascita,
            reg_date,
            payload.stato,
            1 if payload.consenso_privacy else 0,
        ),
    )
    log_audit(conn, user["email"], user["role"], "PATIENT_CREATE", f"patient:{cf}", f"{payload.cognome} {payload.nome}")
    conn.commit()
    conn.close()
    return {"ok": True, "codice_fiscale": cf}


@app.put("/api/patients/{cf}")
def api_update_patient(cf: str, payload: PatientUpdate, user: Dict[str, Any] = Depends(require_user)):
    if user["role"] not in ("Admin", "Segreteria", "Programmatore"):
        raise HTTPException(status_code=403, detail="Operazione non consentita per il ruolo corrente.")
    cf_clean = cf.strip().upper()
    conn = get_connection()
    existing = conn.execute("SELECT * FROM patients WHERE codice_fiscale = ?", (cf_clean,)).fetchone()
    if not existing:
        conn.close()
        raise HTTPException(status_code=404, detail="Paziente non trovato.")

    updates = []
    params: List[Any] = []
    for field in [
        "nome", "cognome", "indirizzo_via", "indirizzo_civico", "indirizzo_cap",
        "indirizzo_comune", "indirizzo_provincia", "email", "telefono_prefisso",
        "telefono_numero", "data_nascita", "stato"
    ]:
        val = getattr(payload, field)
        if val is not None:
            updates.append(f"{field} = ?")
            params.append(val.strip().upper() if field == "indirizzo_provincia" and isinstance(val, str) else val)

    if payload.consenso_privacy is not None:
        updates.append("consenso_privacy = ?")
        params.append(1 if payload.consenso_privacy else 0)

    if updates:
        params.append(cf_clean)
        conn.execute(f"UPDATE patients SET {', '.join(updates)} WHERE codice_fiscale = ?", params)
        log_audit(conn, user["email"], user["role"], "PATIENT_UPDATE", f"patient:{cf_clean}", "Aggiornata scheda anagrafica")
        conn.commit()
    conn.close()
    return {"ok": True}


@app.get("/api/patients/{cf}/consent-form", response_class=HTMLResponse)
def patient_consent_form(cf: str, request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    conn = get_connection()
    patient = conn.execute("SELECT * FROM patients WHERE codice_fiscale = ?", (cf.strip().upper(),)).fetchone()
    conn.close()
    if not patient:
        raise HTTPException(status_code=404, detail="Paziente non trovato.")
    return templates.TemplateResponse(
        request,
        "consent_form.html",
        {"patient": dict(patient), "user": user, "print_date": datetime.now().strftime("%d/%m/%Y")},
    )


# ==================== CARTELLE CLINICHE SOAP ====================

@app.get("/api/soap-records")
def api_list_soap(patient_cf: Optional[str] = None, user: Dict[str, Any] = Depends(require_user)):
    if user["role"] not in ("Osteopata", "Admin", "Programmatore"):
        raise HTTPException(status_code=403, detail="Accesso non consentito.")
    conn = get_connection()
    query = """SELECT sr.*, p.nome AS patient_nome, p.cognome AS patient_cognome,
                     u.nome AS osteopath_nome, u.cognome AS osteopath_cognome
              FROM soap_records sr
              JOIN patients p ON sr.patient_cf = p.codice_fiscale
              JOIN users u ON sr.osteopath_id = u.id
              WHERE 1=1"""
    params: List[Any] = []
    if patient_cf:
        query += " AND sr.patient_cf = ?"
        params.append(patient_cf.strip().upper())
    query += " ORDER BY sr.created_at DESC, sr.id DESC"
    rows = [dict(r) for r in conn.execute(query, params).fetchall()]
    conn.close()
    return rows


@app.post("/api/soap-records")
def api_create_soap(payload: SoapRecordCreate, user: Dict[str, Any] = Depends(require_user)):
    if user["role"] != "Osteopata":
        raise HTTPException(status_code=403, detail="Solo l'Osteopata può compilare e salvare nuove cartelle cliniche SOAP.")
    cf = payload.patient_cf.strip().upper()
    conn = get_connection()
    if not conn.execute("SELECT 1 FROM patients WHERE codice_fiscale = ?", (cf,)).fetchone():
        conn.close()
        raise HTTPException(status_code=404, detail="Paziente non trovato.")

    now_s = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cur = conn.execute(
        """INSERT INTO soap_records
           (patient_cf, osteopath_id, appointment_id, created_at, subjective_anamnesi_remota, subjective_anamnesi_prossima,
            subjective_motivo, red_flags, objective_test, assessment_disfunzioni, plan_tecniche, body_map_pain, session_evolution, exercises_advice)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            cf,
            user["id"],
            payload.appointment_id,
            now_s,
            payload.subjective_anamnesi_remota,
            payload.subjective_anamnesi_prossima,
            payload.subjective_motivo,
            payload.red_flags,
            payload.objective_test,
            payload.assessment_disfunzioni,
            payload.plan_tecniche,
            payload.body_map_pain,
            payload.session_evolution,
            payload.exercises_advice,
        ),
    )
    log_audit(conn, user["email"], user["role"], "SOAP_CREATE", f"soap:{cur.lastrowid}", f"Cartella SOAP paziente {cf}")
    conn.commit()
    conn.close()
    return {"ok": True, "id": cur.lastrowid}


# ==================== LISTINO PRESTAZIONI ====================

@app.get("/api/services")
def api_list_services(user: Dict[str, Any] = Depends(require_user)):
    conn = get_connection()
    rows = [dict(r) for r in conn.execute("SELECT * FROM services WHERE attivo = 1 ORDER BY id ASC").fetchall()]
    conn.close()
    return rows


@app.post("/api/services")
def api_create_service(payload: ServiceCreate, user: Dict[str, Any] = Depends(require_roles(["Admin", "Segreteria", "Programmatore"]))):
    conn = get_connection()
    cur = conn.execute(
        "INSERT INTO services (nome, descrizione, durata_minuti, tariffa, attivo) VALUES (?, ?, ?, ?, 1)",
        (payload.nome.strip(), payload.descrizione.strip(), payload.durata_minuti, payload.tariffa),
    )
    log_audit(conn, user["email"], user["role"], "SERVICE_CREATE", f"service:{cur.lastrowid}", f"{payload.nome} (€ {payload.tariffa})")
    conn.commit()
    conn.close()
    return {"ok": True, "id": cur.lastrowid}


@app.put("/api/services/{service_id}")
def api_update_service(
    service_id: int,
    payload: ServiceUpdate,
    user: Dict[str, Any] = Depends(require_roles(["Admin", "Segreteria", "Programmatore"])),
):
    conn = get_connection()
    existing = conn.execute("SELECT * FROM services WHERE id = ?", (service_id,)).fetchone()
    if not existing:
        conn.close()
        raise HTTPException(status_code=404, detail="Prestazione non trovata.")

    updates: List[str] = []
    params: List[Any] = []
    for field in ["nome", "descrizione", "durata_minuti", "tariffa", "attivo"]:
        val = getattr(payload, field)
        if val is not None:
            updates.append(f"{field} = ?")
            params.append(val.strip() if isinstance(val, str) else val)

    if updates:
        params.append(service_id)
        conn.execute(f"UPDATE services SET {', '.join(updates)} WHERE id = ?", params)
        log_audit(conn, user["email"], user["role"], "SERVICE_UPDATE", f"service:{service_id}", json.dumps(payload.dict(exclude_none=True)))
        conn.commit()
    conn.close()
    return {"ok": True}