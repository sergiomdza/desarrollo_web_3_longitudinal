"""Escenarios de integración con HTTP REAL: simuladores -> Auditorías.

Requiere Auditorías y los tres simuladores en ejecución (procesos locales o pods
de Kind con port-forward) y los tokens de PRUEBA de ``simuladores.tokens paquete``.
Las URLs se pasan por variables (nada fijado en el código):

    AUDITORIAS_URL, SIM_USUARIOS_URL, SIM_PRODUCTOS_URL, SIM_PRESTAMOS_URL, SECRETOS_DIR

Uso (desde backend/audits):

    poetry run python -m simuladores.escenarios normal --salida simuladores/.ejecuciones/normal.json
    #   ... detener Auditorías (kubectl scale deploy/audits-api --replicas=0) ...
    poetry run python -m simuladores.escenarios caida
    #   ... restaurar Auditorías ...
    poetry run python -m simuladores.escenarios recuperacion

Cada paso imprime esperado/obtenido y el request_id para buscarlo en Loki en los
dos servicios. Termina con código 1 si algún paso no coincide.
"""

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import httpx

TIMEOUT = httpx.Timeout(60.0, connect=5.0)   # el simulador puede tardar por sus reintentos acotados


class Ejecucion:
    def __init__(self, secretos: Path):
        self.urls = {
            "auditorias": _url("AUDITORIAS_URL"),
            "usuarios": _url("SIM_USUARIOS_URL"),
            "productos": _url("SIM_PRODUCTOS_URL"),
            "prestamos": _url("SIM_PRESTAMOS_URL"),
        }
        leer = lambda nombre: json.loads((secretos / nombre).read_text(encoding="utf-8"))  # noqa: E731
        self.lector = next(iter(leer("tokens-lector.json").values()))
        self.negativos = leer("tokens-negativos.json")
        self.emisores = {m: leer(f"tokens-{m}.json") for m in ("usuarios", "productos", "prestamos")}
        self.http = httpx.Client(timeout=TIMEOUT)
        self.pasos = []
        self.prefijo = f"esc-{datetime.now(timezone.utc):%Y%m%dT%H%M%S}"

    def rid(self, nombre: str) -> str:
        return f"{self.prefijo}-{nombre}"[:128]

    def paso(self, nombre, metodo, servicio, ruta, esperado, token=None, cuerpo=None, comprobar=None):
        request_id = self.rid(nombre)
        cabeceras = {"X-Request-Id": request_id}
        if token:
            cabeceras["Authorization"] = f"Bearer {token}"
        try:
            r = self.http.request(metodo, self.urls[servicio] + ruta, headers=cabeceras, json=cuerpo)
            estado, datos = r.status_code, _json(r)
            eco = r.headers.get("X-Request-Id")
        except httpx.HTTPError as exc:
            estado, datos, eco = None, {"error_cliente": f"{type(exc).__name__}: {exc}"}, None
        esperados = esperado if isinstance(esperado, tuple) else (esperado,)
        ok = estado in esperados and (comprobar is None or bool(comprobar(datos)))
        self.pasos.append({"paso": nombre, "destino": f"{servicio} {metodo} {ruta}", "esperado": list(esperados),
                           "obtenido": estado, "ok": ok, "request_id": request_id, "request_id_eco": eco,
                           "respuesta": _resumen(datos)})
        print(f"[{'OK ' if ok else 'ERR'}] {nombre:<40} esperado={'/'.join(map(str, esperados)):<8} "
              f"obtenido={estado}  request_id={request_id}")
        return datos or {}

    def operacion(self, nombre, modulo, accion, actor, esperado=201, comprobar=None):
        return self.paso(nombre, "POST", modulo, "/simulacion/operaciones", esperado,
                         cuerpo={"accion": accion, "actor_id": actor}, comprobar=comprobar)

    # ----------------------------------------------------------- escenarios
    def normal(self):
        for servicio in self.urls:
            self.paso(f"health-{servicio}", "GET", servicio, "/health", 200)
        # 1. Evento de cada origen (los 9 tipos), por HTTP real desde cada simulador.
        for modulo, acciones, actores in [
            ("usuarios", ["crear", "cambiar_rol", "eliminar"], ["admin-sim-1", "admin-sim-2", "admin-sim-1"]),
            ("productos", ["crear", "modificar", "eliminar"], ["catalogo-sim-1", "catalogo-sim-2", "catalogo-sim-1"]),
            ("prestamos", ["solicitar", "aprobar", "devolver"], ["solicitante-sim-1", "encargado-sim-1", "encargado-sim-2"]),
        ]:
            for accion, actor in zip(acciones, actores, strict=True):
                self.operacion(f"{modulo}-{accion}", modulo, accion, actor,
                               comprobar=lambda d: d.get("auditoria", {}).get("entregada") is True)
        # 2. Consulta con filtros combinables y permiso GET.
        self.paso("get-filtros-autorizado", "GET", "auditorias",
                  "/auditorias?modulo=prestamos&actor_id=encargado-sim-1&accion=aprobar&limit=5", 200,
                  token=self.lector, comprobar=lambda d: d.get("total", 0) >= 1 and all(
                      i["actor_id"] == "encargado-sim-1" and i["accion"] == "aprobar" for i in d.get("items", [])))
        pagina = self.paso("get-paginado", "GET", "auditorias", "/auditorias?limit=2&offset=0", 200, token=self.lector,
                           comprobar=lambda d: len(d.get("items", [])) <= 2)
        if pagina.get("items"):
            self.paso("get-por-id", "GET", "auditorias", f"/auditorias/{pagina['items'][0]['id']}", 200, token=self.lector)
        self.paso("get-inexistente-404", "GET", "auditorias", f"/auditorias/{uuid4()}", 404, token=self.lector)
        # 3. Rechazos de identidad y permiso.
        self.paso("get-sin-token-401", "GET", "auditorias", "/auditorias", 401)
        self.paso("get-sin-permiso-403", "GET", "auditorias", "/auditorias", 403, token=self.negativos["sin_permiso_get"])
        evento = _evento("usuarios", "crear", "admin-sim-1")
        for caso in ("expirado", "firma_ajena", "audiencia_incorrecta", "emisor_incorrecto"):
            self.paso(f"post-token-{caso}-401", "POST", "auditorias", "/auditorias", 401,
                      token=self.negativos[caso], cuerpo=evento)
        self.paso("post-sin-permiso-403", "POST", "auditorias", "/auditorias", 403,
                  token=self.negativos["sin_permiso_post"], cuerpo=evento)
        self.paso("post-suplanta-actor-403", "POST", "auditorias", "/auditorias", 403,
                  token=self.emisores["usuarios"]["admin-sim-2"], cuerpo=evento)
        self.paso("post-suplanta-modulo-403", "POST", "auditorias", "/auditorias", 403,
                  token=self.emisores["productos"]["catalogo-sim-1"],
                  cuerpo=_evento("usuarios", "crear", "catalogo-sim-1"))
        # 4. Evento inválido (directo, porque los simuladores solo emiten eventos válidos).
        self.paso("post-evento-invalido-422", "POST", "auditorias", "/auditorias", 422,
                  token=self.emisores["usuarios"]["admin-sim-1"], cuerpo={**evento, "accion": "aprobar"})
        # 5. Reintento idéntico y conflicto desde un simulador.
        self.paso("reintento-identico-201-200", "POST", "productos", "/simulacion/escenarios/reintento-identico", 200,
                  comprobar=lambda d: (d.get("primer_envio"), d.get("segundo_envio"), d.get("mismo_registro")) == (201, 200, True))
        self.paso("conflicto-409-sin-reintento", "POST", "usuarios", "/simulacion/escenarios/conflicto", 200,
                  comprobar=lambda d: (d.get("original"), d.get("mismo_id_otros_datos"), d.get("reintentado")) == (201, 409, False))
        # 6. Datos variados y concurrencia moderada de los tres emisores.
        for modulo in ("usuarios", "productos", "prestamos"):
            self.paso(f"demo-{modulo}", "POST", modulo, "/simulacion/demo", 200, cuerpo={"cantidad": 6},
                      comprobar=lambda d: all(r["estado_http"] in (201, 409) for r in d.get("resultados", [])))

    def caida(self):
        """Auditorías detenido: error controlado del emisor, negocio aplicado, evento pendiente."""
        self.operacion("caida-prestamos-solicitar", "prestamos", "solicitar", "solicitante-sim-1", esperado=(503, 504, 502),
                       comprobar=lambda d: d.get("error") == "auditorias_no_disponible" and d.get("destino")
                       and d.get("auditoria", {}).get("pendiente") is True)
        self.operacion("caida-usuarios-cambiar-rol", "usuarios", "cambiar_rol", "admin-sim-1", esperado=(503, 504, 502),
                       comprobar=lambda d: d.get("auditoria", {}).get("pendiente") is True)
        self.paso("caida-pendientes-no-durables", "GET", "prestamos", "/simulacion/pendientes", 200,
                  comprobar=lambda d: d.get("durable") is False and len(d.get("pendientes", [])) >= 1)

    def recuperacion(self):
        """Auditorías restaurado: los pendientes se entregan con su MISMO id_evento, sin duplicados."""
        pendientes = {}
        for modulo in ("prestamos", "usuarios"):
            pendientes[modulo] = [e["id_evento"] for e in self.paso(
                f"recuperacion-lista-{modulo}", "GET", modulo, "/simulacion/pendientes", 200).get("pendientes", [])]
            self.paso(f"recuperacion-reintentar-{modulo}", "POST", modulo, "/simulacion/pendientes/reintentar", 200,
                      comprobar=lambda d: d.get("pendientes_restantes") == 0 and all(
                          r["entregado"] for r in d.get("resultados", [])))
            self.paso(f"recuperacion-reintentar-otra-vez-{modulo}", "POST", modulo, "/simulacion/pendientes/reintentar",
                      200, comprobar=lambda d: d.get("resultados") == [])
        # Sin duplicados: cada id_evento aparece exactamente una vez en la bitácora.
        for modulo, ids in pendientes.items():
            for id_evento in ids:
                actor, accion = {"prestamos": ("solicitante-sim-1", "solicitar"),
                                 "usuarios": ("admin-sim-1", "cambiar_rol")}[modulo]
                # Orden fecha desc: el evento reciente está en la primera página del filtro.
                self.paso(f"sin-duplicado-{id_evento[:8]}", "GET", "auditorias",
                          f"/auditorias?modulo={modulo}&actor_id={actor}&accion={accion}&limit=100", 200,
                          token=self.lector,
                          comprobar=lambda d, i=id_evento: sum(x["id_evento"] == i for x in d.get("items", [])) == 1)
        self.operacion("recuperacion-operacion-nueva", "prestamos", "solicitar", "solicitante-sim-1")


def _evento(modulo, accion, actor):
    return {"id_evento": str(uuid4()), "modulo": modulo, "accion": accion, "actor_id": actor,
            "recurso_id": f"{modulo}-escenario", "fecha": datetime.now(timezone.utc).isoformat(),
            "detalles": {"simulacion": True, "escenario": True}}


def _url(variable):
    valor = os.getenv(variable, "").rstrip("/")
    if not valor.startswith(("http://", "https://")):
        raise SystemExit(f"Definir {variable} (URL base; p. ej. DNS del Service o port-forward documentado)")
    return valor


def _json(r):
    try:
        return r.json()
    except ValueError:
        return {"texto": r.text[:300]}


def _resumen(datos):
    texto = json.dumps(datos, ensure_ascii=False, default=str)
    return datos if len(texto) <= 1500 else {"resumen": texto[:1500] + "..."}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("escenario", choices=["normal", "caida", "recuperacion"])
    parser.add_argument("--secretos", type=Path, default=Path(os.getenv("SECRETOS_DIR", "simuladores/.secretos")))
    parser.add_argument("--salida", type=Path, help="JSON con el resultado de cada paso")
    args = parser.parse_args(argv)
    ejecucion = Ejecucion(args.secretos)
    inicio = datetime.now(timezone.utc).isoformat(timespec="seconds")
    getattr(ejecucion, args.escenario)()
    fallidos = [p for p in ejecucion.pasos if not p["ok"]]
    print(f"\n{len(ejecucion.pasos) - len(fallidos)}/{len(ejecucion.pasos)} pasos OK ({args.escenario})")
    if args.salida:
        args.salida.parent.mkdir(parents=True, exist_ok=True)
        args.salida.write_text(json.dumps({
            "tipo_evidencia": "simulador -> Auditorías (tokens del emisor de PRUEBA, no de Usuarios real)",
            "escenario": args.escenario, "inicio_utc": inicio, "urls": ejecucion.urls,
            "pasos": ejecucion.pasos,
        }, indent=2, ensure_ascii=False), encoding="utf-8")
    return 1 if fallidos else 0


if __name__ == "__main__":
    sys.exit(main())
