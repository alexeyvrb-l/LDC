
from fastapi import FastAPI, UploadFile, File, HTTPException, Request, BackgroundTasks, Form
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.middleware.cors import CORSMiddleware
from typing import Optional, List
from uuid import uuid4
import os
from pathlib import Path

from core.cleaner import clean_file

app = FastAPI(title="LDC", version="0.7")

BASE_DIR = Path(__file__).resolve().parent
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

TMP_DIR = os.environ.get("TMP_DIR", "/tmp/ldc")
os.makedirs(TMP_DIR, exist_ok=True)

SUPPORTED = ("docx", "txt", "eml")

DATA_GROUPS = [
    (
        "Персональные данные",
        [
            ("person_names", "Имена физических лиц"),
            ("birth_dates", "Даты рождения"),
            ("passport_data", "Паспортные данные"),
        ],
    ),
    (
        "Контактная информация",
        [
            ("addresses", "Адреса (включая топонимы)"),
            ("emails", "Адреса электронной почты"),
            ("phones", "Номера телефонов"),
        ],
    ),
    (
        "Организации",
        [
            ("organization_names", "Наименования организаций"),
            ("organization_details", "Реквизиты организацией"),
        ],
    ),
    (
        "Документы",
        [
            ("contracts", "Номера и даты договоров"),
            ("poa", "Номера и даты доверенностей"),
        ],
    ),
    (
        "Финансы",
        [
            ("bank_details", "Банковские реквизиты"),
            ("amounts", "Суммы денег"),
        ],
    ),
    (
        "Прочее",
        [
            ("arbitrary_dates", "Произвольные даты"),
        ],
    ),
]


@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    return templates.TemplateResponse(
        "index.html",
        {"request": request, "supported": ", ".join(SUPPORTED), "data_groups": DATA_GROUPS},
    )

@app.post("/clean")
async def clean(
    background_tasks: BackgroundTasks,
    profile: Optional[str] = "generic",
    types: List[str] = Form(None),
    remove_images: bool = Form(False),
    file: UploadFile = File(...),
):
    filename = file.filename or "upload"
    suffix = filename.lower().split(".")[-1]
    if suffix not in SUPPORTED:
        raise HTTPException(status_code=400, detail=f"Supported formats: {', '.join(SUPPORTED).upper()}")

    max_size = 20 * 1024 * 1024
    content = await file.read()
    if len(content) > max_size:
        raise HTTPException(status_code=413, detail="File too large (limit 20 MB)")

    uid = str(uuid4())
    src_path = os.path.join(TMP_DIR, f"{uid}.{suffix}")
    with open(src_path, "wb") as f:
        f.write(content)

    enabled = set(types or [])
    try:
        cleaned_path = clean_file(
            src_path,
            profile=profile or "generic",
            enabled_types=enabled,
            remove_images=remove_images,
        )
    except Exception as e:
        os.remove(src_path)
        return JSONResponse(status_code=500, content={"error": f"cleaning_failed: {type(e).__name__}"})

    background_tasks.add_task(os.remove, src_path)
    background_tasks.add_task(os.remove, cleaned_path)

    download_name = filename.rsplit(".", 1)[0] + "_cleaned." + suffix
    return FileResponse(
        cleaned_path,
        filename=download_name,
        media_type="application/octet-stream",
        background=background_tasks,
    )
