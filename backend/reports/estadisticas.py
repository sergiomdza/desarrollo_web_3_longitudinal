"""Cálculo de estadísticas: funciones puras sobre los datos de Préstamos y Categorías."""

from collections import Counter
from datetime import datetime, timezone


def _fecha(valor) -> datetime | None:
    """Convierte una fecha ISO 8601; sin zona horaria se asume UTC."""
    try:
        fecha = datetime.fromisoformat(valor)
    except (TypeError, ValueError):
        return None
    return fecha if fecha.tzinfo else fecha.replace(tzinfo=timezone.utc)


def en_periodo(prestamos: list[dict], inicio: datetime, fin: datetime) -> list[dict]:
    """Préstamos creados dentro del periodo."""
    inicio, fin = (f if f.tzinfo else f.replace(tzinfo=timezone.utc) for f in (inicio, fin))
    return [p for p in prestamos if (f := _fecha(p.get("created_at"))) and inicio <= f <= fin]


def de_prestamos(prestamos: list[dict], ahora: datetime | None = None) -> dict:
    ahora = ahora or datetime.now(timezone.utc)
    duraciones = []
    vencidos = 0
    for p in prestamos:
        recibe, devuelve = _fecha(p.get("receive_date")), _fecha(p.get("return_date"))
        if recibe and devuelve:
            duraciones.append((devuelve - recibe).total_seconds() / 86400)
        if p.get("status") == "Lended" and devuelve and devuelve < ahora:
            vencidos += 1

    solicitados = Counter(str(a) for p in prestamos for a in p.get("id_activos") or [])
    return {
        "total": len(prestamos),
        "por_estado": dict(Counter(p.get("status") or "desconocido" for p in prestamos)),
        "por_aprobacion": dict(Counter(p.get("approval") or "desconocido" for p in prestamos)),
        "vencidos": vencidos,
        "duracion_promedio_dias": round(sum(duraciones) / len(duraciones), 2) if duraciones else 0.0,
        "activos_mas_solicitados": [
            {"id_activo": activo, "solicitudes": n} for activo, n in solicitados.most_common(5)
        ],
    }


def de_activos(activos: list[dict]) -> dict:
    por_estado = Counter(a.get("estado") or "desconocido" for a in activos)
    total = len(activos)
    return {
        "total": total,
        "por_estado": dict(por_estado),
        "por_categoria": dict(
            Counter((a.get("categoria") or {}).get("nombre") or "sin categoría" for a in activos)
        ),
        "por_ubicacion": dict(
            Counter((a.get("ubicacion") or {}).get("nombre") or "sin ubicación" for a in activos)
        ),
        "valor_total": round(sum(a.get("valor_adquisicion") or 0 for a in activos), 2),
        "tasa_ocupacion": round(por_estado["prestado"] / total, 4) if total else 0.0,
    }


def metricas_de_reporte(tipo: str, prestamos: list[dict], activos: list[dict]) -> dict[str, float]:
    """Aplana las estadísticas al formato {nombre: número} que guarda un reporte."""
    p, a = de_prestamos(prestamos), de_activos(activos)
    de_tipo_prestamos = {
        "total_prestamos": p["total"],
        "prestamos_activos": p["por_estado"].get("Lended", 0),
        "prestamos_completados": p["por_estado"].get("Completed", 0),
        "prestamos_vencidos": p["vencidos"],
        "duracion_promedio_dias": p["duracion_promedio_dias"],
    }
    de_tipo_inventario = {
        "activos_totales": a["total"],
        "activos_disponibles": a["por_estado"].get("libre", 0),
        "valor_total": a["valor_total"],
    }
    if tipo == "prestamos":
        return de_tipo_prestamos
    if tipo == "inventario":
        return de_tipo_inventario
    return {
        "total_prestamos": p["total"],
        "activos_totales": a["total"],
        "tasa_ocupacion": a["tasa_ocupacion"],
    }
