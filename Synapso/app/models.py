from __future__ import annotations
from typing import Optional, List
from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    role: str
    email: str
    password: str
    cf_id: Optional[str] = None


class PasswordChangeRequest(BaseModel):
    current_password: str
    new_password: str
    new_email: Optional[str] = None


class AdminResetCredentialsRequest(BaseModel):
    user_id: int
    new_email: Optional[str] = None
    new_password: Optional[str] = None
    new_cf_id: Optional[str] = None
    new_role: Optional[str] = None


class AppointmentCreate(BaseModel):
    patient_cf: str
    osteopath_id: int
    room: str = "Sala 1"
    start_datetime: str
    end_datetime: str
    service_id: int
    status: str = "Prenotato"
    notes: str = ""


class AppointmentUpdate(BaseModel):
    osteopath_id: Optional[int] = None
    room: Optional[str] = None
    start_datetime: Optional[str] = None
    end_datetime: Optional[str] = None
    service_id: Optional[int] = None
    status: Optional[str] = None
    notes: Optional[str] = None


class WaitlistCreate(BaseModel):
    patient_cf: str
    preferred_osteopath_id: Optional[int] = None
    preferred_time_window: str = "Qualsiasi orario"
    notes: str = ""


class PatientCreate(BaseModel):
    codice_fiscale: str
    nome: str
    cognome: str
    indirizzo_via: str
    indirizzo_civico: str
    indirizzo_cap: str
    indirizzo_comune: str
    indirizzo_provincia: str
    email: str
    telefono_prefisso: str = "+39"
    telefono_numero: str
    data_nascita: str
    stato: str = "Attivo"
    consenso_privacy: bool = False


class PatientUpdate(BaseModel):
    nome: Optional[str] = None
    cognome: Optional[str] = None
    indirizzo_via: Optional[str] = None
    indirizzo_civico: Optional[str] = None
    indirizzo_cap: Optional[str] = None
    indirizzo_comune: Optional[str] = None
    indirizzo_provincia: Optional[str] = None
    email: Optional[str] = None
    telefono_prefisso: Optional[str] = None
    telefono_numero: Optional[str] = None
    data_nascita: Optional[str] = None
    stato: Optional[str] = None
    consenso_privacy: Optional[bool] = None


class SoapRecordCreate(BaseModel):
    patient_cf: str
    appointment_id: Optional[int] = None
    subjective_anamnesi_remota: str = ""
    subjective_anamnesi_prossima: str = ""
    subjective_motivo: str = ""
    red_flags: str = "Nessuna red flag rilevata"
    objective_test: str = ""
    assessment_disfunzioni: str = ""
    plan_tecniche: str = ""
    body_map_pain: str = ""
    session_evolution: str = ""
    exercises_advice: str = ""


class ServiceCreate(BaseModel):
    nome: str
    descrizione: str = ""
    durata_minuti: int = 45
    tariffa: float = 70.0


class ServiceUpdate(BaseModel):
    nome: Optional[str] = None
    descrizione: Optional[str] = None
    durata_minuti: Optional[int] = None
    tariffa: Optional[float] = None


class InvoiceCreate(BaseModel):
    patient_cf: str
    osteopath_id: int
    service_id: int
    imponibile: float
    pagamento_metodo: str = "POS / Carta"
    invia_sts: bool = True


class CashflowExpenseCreate(BaseModel):
    categoria: str
    descrizione: str
    importo: float
    data_operazione: str


class SupplyItemCreate(BaseModel):
    nome_articolo: str
    categoria: str = "Ambulatorio"
    quantita: int = 1
    priorita: str = "Media"
    costo_stimato: float = 0.0
    note: str = ""


class StaffCreate(BaseModel):
    codice_fiscale_id: str
    nome: str
    cognome: str
    email: str
    password: str
    role: str = "Osteopata"
    specializzazione: str = "Osteopatia Strutturale"
    compenso_tipo: str = "Percentuale"
    compenso_valore: float = 50.0
    attivo: bool = True


class StaffUpdate(BaseModel):
    codice_fiscale_id: Optional[str] = None
    nome: Optional[str] = None
    cognome: Optional[str] = None
    email: Optional[str] = None
    password: Optional[str] = None
    specializzazione: Optional[str] = None
    compenso_tipo: Optional[str] = None
    compenso_valore: Optional[float] = None
    attivo: Optional[bool] = None


class ProjectTicketCreate(BaseModel):
    titolo: str
    tipo: str = "Nuova Funzionalità"
    priorita: str = "Media"
    stato: str = "Aperto"
    release_notes: str = ""


class ProjectTicketUpdate(BaseModel):
    titolo: Optional[str] = None
    tipo: Optional[str] = None
    priorita: Optional[str] = None
    stato: Optional[str] = None
    release_notes: Optional[str] = None


class IntegrationConfigUpdate(BaseModel):
    smtp_host: str
    smtp_port: int
    smtp_user: str
    smtp_sender: str
    sts_enabled: bool
    sts_pin: str
    sts_fiscal_code: str
    reminder_whatsapp_enabled: bool
    reminder_email_enabled: bool
    reminder_sms_enabled: bool
    reminder_hours_before: int
