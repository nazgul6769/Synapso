import os
import sqlite3
import hashlib
import secrets
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

DB_PATH = os.environ.get("DATABASE_PATH", "data/agenda_osteo.db")


def hash_password(password: str, salt: Optional[str] = None) -> str:
    if salt is None:
        salt = secrets.token_hex(8)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000).hex()
    return f"{salt}${digest}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        salt, digest = stored_hash.split("$", 1)
        check = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000).hex()
        return secrets.compare_digest(check, digest)
    except Exception:
        return False


def get_connection() -> sqlite3.Connection:
    os.makedirs(os.path.dirname(DB_PATH) if os.path.dirname(DB_PATH) else ".", exist_ok=True)
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def log_audit(conn: sqlite3.Connection, actor_email: str, actor_role: str, action: str, target: str, details: str = "") -> None:
    conn.execute(
        """INSERT INTO audit_logs (timestamp, actor_email, actor_role, action, target, details)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), actor_email, actor_role, action, target, details),
    )


def init_db() -> None:
    conn = get_connection()
    cur = conn.cursor()

    cur.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            codice_fiscale_id TEXT UNIQUE,
            nome TEXT NOT NULL,
            cognome TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL CHECK (role IN ('Admin', 'Osteopata', 'Segreteria', 'Programmatore')),
            specializzazione TEXT DEFAULT '',
            compenso_tipo TEXT DEFAULT 'Percentuale',
            compenso_valore REAL DEFAULT 0.0,
            attivo INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS patients (
            codice_fiscale TEXT PRIMARY KEY,
            nome TEXT NOT NULL,
            cognome TEXT NOT NULL,
            indirizzo_via TEXT NOT NULL,
            indirizzo_civico TEXT NOT NULL,
            indirizzo_cap TEXT NOT NULL,
            indirizzo_comune TEXT NOT NULL,
            indirizzo_provincia TEXT NOT NULL,
            email TEXT NOT NULL,
            telefono_prefisso TEXT NOT NULL DEFAULT '+39',
            telefono_numero TEXT NOT NULL,
            data_nascita TEXT NOT NULL,
            data_registrazione TEXT NOT NULL,
            stato TEXT NOT NULL DEFAULT 'Attivo' CHECK (stato IN ('Attivo', 'Inattivo', 'Bloccato')),
            consenso_privacy INTEGER NOT NULL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS services (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nome TEXT NOT NULL,
            descrizione TEXT DEFAULT '',
            durata_minuti INTEGER NOT NULL DEFAULT 45,
            tariffa REAL NOT NULL DEFAULT 70.0,
            attivo INTEGER NOT NULL DEFAULT 1
        );

        CREATE TABLE IF NOT EXISTS appointments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            patient_cf TEXT NOT NULL,
            osteopath_id INTEGER NOT NULL,
            service_id INTEGER NOT NULL,
            room TEXT NOT NULL DEFAULT 'Sala 1',
            start_datetime TEXT NOT NULL,
            end_datetime TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'Prenotato' CHECK (status IN ('Prenotato', 'In sala d''attesa', 'In corso', 'Completato', 'Assente')),
            notes TEXT DEFAULT '',
            reminder_sent_at TEXT,
            FOREIGN KEY (patient_cf) REFERENCES patients(codice_fiscale) ON DELETE CASCADE,
            FOREIGN KEY (osteopath_id) REFERENCES users(id),
            FOREIGN KEY (service_id) REFERENCES services(id)
        );

        CREATE TABLE IF NOT EXISTS waitlist (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            patient_cf TEXT NOT NULL,
            preferred_osteopath_id INTEGER,
            preferred_time_window TEXT NOT NULL,
            notes TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            FOREIGN KEY (patient_cf) REFERENCES patients(codice_fiscale) ON DELETE CASCADE,
            FOREIGN KEY (preferred_osteopath_id) REFERENCES users(id)
        );

        CREATE TABLE IF NOT EXISTS soap_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            patient_cf TEXT NOT NULL,
            osteopath_id INTEGER NOT NULL,
            appointment_id INTEGER,
            created_at TEXT NOT NULL,
            subjective_anamnesi_remota TEXT DEFAULT '',
            subjective_anamnesi_prossima TEXT DEFAULT '',
            subjective_motivo TEXT DEFAULT '',
            red_flags TEXT DEFAULT '',
            objective_test TEXT DEFAULT '',
            assessment_disfunzioni TEXT DEFAULT '',
            plan_tecniche TEXT DEFAULT '',
            body_map_pain TEXT DEFAULT '',
            session_evolution TEXT DEFAULT '',
            exercises_advice TEXT DEFAULT '',
            FOREIGN KEY (patient_cf) REFERENCES patients(codice_fiscale) ON DELETE CASCADE,
            FOREIGN KEY (osteopath_id) REFERENCES users(id)
        );

        CREATE TABLE IF NOT EXISTS invoices (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            numero_fattura TEXT UNIQUE NOT NULL,
            data_emissione TEXT NOT NULL,
            patient_cf TEXT NOT NULL,
            osteopath_id INTEGER NOT NULL,
            service_id INTEGER NOT NULL,
            imponibile REAL NOT NULL,
            bollo_virtuale REAL NOT NULL DEFAULT 0.0,
            totale REAL NOT NULL,
            pagamento_metodo TEXT NOT NULL,
            issued_by_role TEXT NOT NULL,
            issued_by_email TEXT NOT NULL,
            sts_status TEXT NOT NULL DEFAULT 'Pronto per Invio XML STS',
            FOREIGN KEY (patient_cf) REFERENCES patients(codice_fiscale),
            FOREIGN KEY (osteopath_id) REFERENCES users(id),
            FOREIGN KEY (service_id) REFERENCES services(id)
        );

        CREATE TABLE IF NOT EXISTS cashflow_entries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tipo TEXT NOT NULL CHECK (tipo IN ('Entrata', 'Uscita')),
            categoria TEXT NOT NULL,
            descrizione TEXT NOT NULL,
            importo REAL NOT NULL,
            data_operazione TEXT NOT NULL,
            riferimento_fattura_id INTEGER,
            stato_approvazione TEXT NOT NULL DEFAULT 'Approvato',
            created_by_role TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS supply_cart (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nome_articolo TEXT NOT NULL,
            categoria TEXT NOT NULL DEFAULT 'Ambulatorio',
            quantita INTEGER NOT NULL DEFAULT 1,
            priorita TEXT NOT NULL DEFAULT 'Media' CHECK (priorita IN ('Bassa', 'Media', 'Alta', 'Urgente')),
            costo_stimato REAL NOT NULL DEFAULT 0.0,
            note TEXT DEFAULT '',
            requested_by_email TEXT NOT NULL,
            requested_by_role TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'In attesa approvazione' CHECK (status IN ('In attesa approvazione', 'Approvato e contabilizzato', 'Rifiutato')),
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS project_tickets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            titolo TEXT NOT NULL,
            tipo TEXT NOT NULL DEFAULT 'Nuova Funzionalità',
            priorita TEXT NOT NULL DEFAULT 'Media',
            stato TEXT NOT NULL DEFAULT 'Aperto',
            release_notes TEXT DEFAULT '',
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS audit_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL,
            actor_email TEXT NOT NULL,
            actor_role TEXT NOT NULL,
            action TEXT NOT NULL,
            target TEXT NOT NULL,
            details TEXT DEFAULT ''
        );

        CREATE TABLE IF NOT EXISTS system_config (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        """
    )

    # Seed default users
    default_users = [
        ("BNCLRA75M41F205X", "Laura", "Bianchi", "admin@agendaosteo.it", hash_password("Admin123!"), "Admin", "Direzione Sanitaria & Osteopatia", "Fisso", 0.0, 1),
        ("VRDGPP88D12F205K", "Giuseppe", "Verdi", "giuseppe.verdi@agendaosteo.it", hash_password("Osteo123!"), "Osteopata", "Osteopatia Strutturale & Sportiva", "Percentuale", 55.0, 1),
        ("RSSMRA91S55F205W", "Maria", "Rossi", "maria.rossi@agendaosteo.it", hash_password("Osteo123!"), "Osteopata", "Osteopatia Pediatrica & Cranio-Sacrale", "Percentuale", 50.0, 1),
        ("CNTFLN94H61F205Y", "Elena", "Conti", "segreteria@agendaosteo.it", hash_password("Segret123!"), "Segreteria", "Accettazione & Front-Office", "Fisso", 1600.0, 1),
        ("DEVLRT90A01F205Z", "Alberto", "Dev", "dev@agendaosteo.it", hash_password("Dev123!"), "Programmatore", "System Admin & Sviluppo", "Fisso", 0.0, 1),
    ]
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    for u in default_users:
        cur.execute(
            """INSERT OR IGNORE INTO users
               (codice_fiscale_id, nome, cognome, email, password_hash, role, specializzazione, compenso_tipo, compenso_valore, attivo, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (*u, now_str),
        )

    # Seed services
    default_services = [
        ("Prima visita osteopatica", "Valutazione posturale, anamnesi completa e primo trattamento", 60, 95.0, 1),
        ("Trattamento osteopatico", "Seduta di riequilibrio osteopatico strutturale, viscerale o cranio-sacrale", 45, 70.0, 1),
        ("Osteopatia pediatrica", "Trattamento dolce dedicato a neonati, bambini e adolescenti", 45, 80.0, 1),
        ("Trattamento ATM", "Valutazione e trattamento dell'articolazione temporo-mandibolare e cervicale", 45, 75.0, 1),
    ]
    if cur.execute("SELECT COUNT(*) FROM services").fetchone()[0] == 0:
        cur.executemany(
            "INSERT INTO services (nome, descrizione, durata_minuti, tariffa, attivo) VALUES (?, ?, ?, ?, ?)",
            default_services,
        )

    # Seed patients
    today = datetime.now().date()
    default_patients = [
        ("FRRLCU85M10F205A", "Luca", "Ferraro", "Via Roma", "24", "20121", "Milano", "MI", "luca.ferraro@esempio.it", "+39", "3331234567", "1985-08-10", str(today - timedelta(days=90)), "Attivo", 1),
        ("GLLBNC92R52H501B", "Bianca", "Galli", "Corso Italia", "108", "00187", "Roma", "RM", "bianca.galli@esempio.it", "+39", "3479876543", "1992-10-12", str(today - timedelta(days=45)), "Attivo", 1),
        ("MRTNCL79C03L219C", "Nicola", "Martini", "Via Po", "15", "10124", "Torino", "TO", "nicola.martini@esempio.it", "+39", "3205551122", "1979-03-03", str(today - timedelta(days=30)), "Bloccato", 0),
    ]
    for p in default_patients:
        cur.execute(
            """INSERT OR IGNORE INTO patients
               (codice_fiscale, nome, cognome, indirizzo_via, indirizzo_civico, indirizzo_cap, indirizzo_comune, indirizzo_provincia,
                email, telefono_prefisso, telefono_numero, data_nascita, data_registrazione, stato, consenso_privacy)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            p,
        )

    # Seed appointments for today
    ost1 = cur.execute("SELECT id FROM users WHERE email = 'giuseppe.verdi@agendaosteo.it'").fetchone()
    ost2 = cur.execute("SELECT id FROM users WHERE email = 'maria.rossi@agendaosteo.it'").fetchone()
    srv1 = cur.execute("SELECT id FROM services LIMIT 1").fetchone()
    srv2 = cur.execute("SELECT id FROM services LIMIT 1 OFFSET 1").fetchone()
    if ost1 and ost2 and srv1 and srv2 and cur.execute("SELECT COUNT(*) FROM appointments").fetchone()[0] == 0:
        d_str = today.strftime("%Y-%m-%d")
        seed_appts = [
            ("FRRLCU85M10F205A", ost1["id"], srv1["id"], "Sala 1 (Lettino A)", f"{d_str}T09:00", f"{d_str}T10:00", "Completato", "Lombalgia acuta in miglioramento", None),
            ("GLLBNC92R52H501B", ost2["id"], srv2["id"], "Sala 2 (Lettino B)", f"{d_str}T10:30", f"{d_str}T11:15", "In sala d'attesa", "Controllo posturale e cervicale", None),
            ("FRRLCU85M10F205A", ost1["id"], srv2["id"], "Sala 1 (Lettino A)", f"{d_str}T16:00", f"{d_str}T16:45", "Prenotato", "Seduta di mantenimento", None),
        ]
        cur.executemany(
            """INSERT INTO appointments
               (patient_cf, osteopath_id, service_id, room, start_datetime, end_datetime, status, notes, reminder_sent_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            seed_appts,
        )

    # Seed SOAP clinical record
    if ost1 and cur.execute("SELECT COUNT(*) FROM soap_records").fetchone()[0] == 0:
        cur.execute(
            """INSERT INTO soap_records
               (patient_cf, osteopath_id, appointment_id, created_at, subjective_anamnesi_remota, subjective_anamnesi_prossima,
                subjective_motivo, red_flags, objective_test, assessment_disfunzioni, plan_tecniche, body_map_pain, session_evolution, exercises_advice)
               VALUES (?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                "FRRLCU85M10F205A",
                ost1["id"],
                now_str,
                "Pregressa distorsione caviglia dx a 19 anni; sedentarietà lavorativa.",
                "Dolore lombare basso comparso 10 giorni fa dopo sollevamento carichi.",
                "Lombalgia destra con rigidità mattutina",
                "Nessun deficit neurologico periferico o red flag sistemica.",
                "Test di flessione in piedi positivo a dx; mobilità L4-L5 ridotta; test bacino in carico.",
                "Disfunzione somatica lombare L4-L5 in ERS dx; restrizione ileo-psoas dx.",
                "Tecniche MET, inibizione muscolare, mobilizzazione dolce L4-L5 e rilascio psoas.",
                "Zona lombare paravertebrale destra (VAS 6/10 -> 3/10)",
                "Riduzione del dolore e maggiore scioltezza nella flessione del tronco.",
                "Camminata 25 min al giorno, stretching dolce psoas, evitare carichi torsionali.",
            ),
        )

    # Seed initial cashflow & invoice
    if ost1 and srv1 and cur.execute("SELECT COUNT(*) FROM invoices").fetchone()[0] == 0:
        cur.execute(
            """INSERT INTO invoices
               (numero_fattura, data_emissione, patient_cf, osteopath_id, service_id, imponibile, bollo_virtuale, totale, pagamento_metodo, issued_by_role, issued_by_email, sts_status)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            ("FT-2026-0001", str(today), "FRRLCU85M10F205A", ost1["id"], srv1["id"], 95.0, 2.0, 97.0, "POS / Carta", "Admin", "admin@agendaosteo.it", "Pronto per Invio XML STS"),
        )
        cur.execute(
            """INSERT INTO cashflow_entries
               (tipo, categoria, descrizione, importo, data_operazione, riferimento_fattura_id, stato_approvazione, created_by_role)
               VALUES ('Entrata', 'Fattura Sanitaria', 'Fattura FT-2026-0001 - Luca Ferraro', 97.0, ?, 1, 'Approvato', 'Admin')""",
            (str(today),),
        )
        cur.execute(
            """INSERT INTO cashflow_entries
               (tipo, categoria, descrizione, importo, data_operazione, riferimento_fattura_id, stato_approvazione, created_by_role)
               VALUES ('Uscita', 'Affitto Studio', 'Canone mensile studio osteopatico', 1100.0, ?, NULL, 'Approvato', 'Admin')""",
            (str(today),),
        )

    # Seed supply cart item
    if cur.execute("SELECT COUNT(*) FROM supply_cart").fetchone()[0] == 0:
        cur.execute(
            """INSERT INTO supply_cart
               (nome_articolo, categoria, quantita, priorita, costo_stimato, note, requested_by_email, requested_by_role, status, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'In attesa approvazione', ?)""",
            ("Rotoli carta per lettino (conf. 6 pz)", "Ambulatorio", 2, "Alta", 36.0, "Scorta in esaurimento in Sala 1 e Sala 2", "segreteria@agendaosteo.it", "Segreteria", now_str),
        )

    # Seed developer ticket
    if cur.execute("SELECT COUNT(*) FROM project_tickets").fetchone()[0] == 0:
        cur.execute(
            """INSERT INTO project_tickets
               (titolo, tipo, priorita, stato, release_notes, updated_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            ("Esportazione massiva XML Sistema Tessera Sanitaria (730)", "Integrazione STS", "Alta", "In Corso", "Modulo di validazione CF e bollo virtuale 2,00 EUR attivo in /Fatturazione.", now_str),
        )

    # Seed default system config
    default_cfg = {
        "smtp_host": "smtp.esempio.it",
        "smtp_port": "587",
        "smtp_user": "noreply@studio-osteopatia.it",
        "smtp_sender": "Studio Osteopatico <noreply@studio-osteopatia.it>",
        "sts_enabled": "1",
        "sts_pin": "123456",
        "sts_fiscal_code": "BNCLRA75M41F205X",
        "reminder_whatsapp_enabled": "1",
        "reminder_email_enabled": "1",
        "reminder_sms_enabled": "0",
        "reminder_hours_before": "24",
    }
    for k, v in default_cfg.items():
        cur.execute("INSERT OR IGNORE INTO system_config (key, value) VALUES (?, ?)", (k, v))

    log_audit(conn, "system@agendaosteo.it", "Programmatore", "INIT_DB", "agenda_osteo.db", "Database inizializzato con dati dimostrativi")
    conn.commit()
    conn.close()


def get_config_dict(conn: sqlite3.Connection) -> Dict[str, Any]:
    rows = conn.execute("SELECT key, value FROM system_config").fetchall()
    raw = {r["key"]: r["value"] for r in rows}
    return {
        "smtp_host": raw.get("smtp_host", "smtp.esempio.it"),
        "smtp_port": int(raw.get("smtp_port", "587")),
        "smtp_user": raw.get("smtp_user", "noreply@studio-osteopatia.it"),
        "smtp_sender": raw.get("smtp_sender", "Studio Osteopatico <noreply@studio-osteopatia.it>"),
        "sts_enabled": raw.get("sts_enabled", "1") == "1",
        "sts_pin": raw.get("sts_pin", "123456"),
        "sts_fiscal_code": raw.get("sts_fiscal_code", "BNCLRA75M41F205X"),
        "reminder_whatsapp_enabled": raw.get("reminder_whatsapp_enabled", "1") == "1",
        "reminder_email_enabled": raw.get("reminder_email_enabled", "1") == "1",
        "reminder_sms_enabled": raw.get("reminder_sms_enabled", "0") == "1",
        "reminder_hours_before": int(raw.get("reminder_hours_before", "24")),
    }
