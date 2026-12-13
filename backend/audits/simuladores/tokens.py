"""Emisor de tokens de PRUEBA para el entorno aislado (NO es Usuarios y Autenticación).

Genera un par RSA local y firma JWT RS256 con un emisor/audiencia propios de la
simulación. La clave privada solo existe en el directorio indicado (ignorado por
Git) de la máquina que corre la prueba; Auditorías recibe únicamente la pública.
Este emisor no se despliega ni se incluye en la imagen de la API.

Desde backend/audits:

    poetry run python -m simuladores.tokens paquete --dir simuladores/.secretos
    poetry run python -m simuladores.tokens emitir --dir simuladores/.secretos \
        --sub auditor-sim-1 --permisos AUDITORIAS:GET

``paquete`` escribe: claves, tokens por emisor simulado, token lector, tokens
NEGATIVOS para escenarios (expirado, firma ajena, audiencia/emisor incorrectos,
sin permiso), ``credenciales.json`` con el formato de carga/ y ``api.env`` para
configurar la verificación de la API. Nada de eso se versiona.
"""

import argparse
import json
import os
import sys
import time
from pathlib import Path
from uuid import uuid4

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

EMISOR_SIMULADO = "urn:equipo1:simulacion:emisor-tokens-pruebas"
AUDIENCIA = "auditorias"
VIDA_MAXIMA_S = 86400

# Actores ficticios por emisor simulado. El actor es el sub del token.
ACTORES = {
    "usuarios": ["admin-sim-1", "admin-sim-2"],
    "productos": ["catalogo-sim-1", "catalogo-sim-2"],
    "prestamos": ["solicitante-sim-1", "encargado-sim-1", "encargado-sim-2"],
}
LECTOR = "auditor-sim-1"


def generar_claves(directorio: Path, forzar: bool = False) -> tuple[Path, Path]:
    directorio.mkdir(parents=True, exist_ok=True)
    privada, publica = directorio / "privada.pem", directorio / "publica.pem"
    if privada.exists() and not forzar:
        return privada, publica
    clave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    privada.write_bytes(clave.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                            serialization.NoEncryption()))
    try:
        os.chmod(privada, 0o600)
    except OSError:
        pass
    publica.write_bytes(clave.public_key().public_bytes(serialization.Encoding.PEM,
                                                         serialization.PublicFormat.SubjectPublicKeyInfo))
    return privada, publica


def emitir(clave_privada: str, sub: str, permisos=(), modulos=(), vida_s: int = 3600,
           emisor: str = EMISOR_SIMULADO, audiencia: str = AUDIENCIA, ahora: int | None = None) -> str:
    if not 0 < vida_s <= VIDA_MAXIMA_S:
        raise ValueError(f"vida_s debe estar entre 1 y {VIDA_MAXIMA_S}")
    ahora = int(time.time()) if ahora is None else ahora
    claims = {
        "iss": emisor, "aud": audiencia, "sub": sub, "iat": ahora, "exp": ahora + vida_s,
        "jti": str(uuid4()), "permisos": list(permisos), "modulos": list(modulos),
        "simulacion": True,   # marca visible: token de prueba, no emitido por Usuarios real
    }
    return jwt.encode(claims, clave_privada, algorithm="RS256", headers={"kid": "simulacion"})


def paquete(directorio: Path, vida_s: int) -> dict:
    privada_ruta, publica_ruta = generar_claves(directorio)
    privada = privada_ruta.read_text()
    ajena = rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()

    def escribir(nombre, datos):
        ruta = directorio / nombre
        ruta.write_text(json.dumps(datos, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return ruta

    emisores = {}
    for modulo, actores in ACTORES.items():
        emisores[modulo] = {a: emitir(privada, a, ["AUDITORIAS:POST"], [modulo], vida_s) for a in actores}
        escribir(f"tokens-{modulo}.json", emisores[modulo])
    lector = emitir(privada, LECTOR, ["AUDITORIAS:GET"], [], vida_s)
    escribir("tokens-lector.json", {LECTOR: lector})
    negativos = {
        "expirado": emitir(privada, "admin-sim-1", ["AUDITORIAS:POST", "AUDITORIAS:GET"], ["usuarios"], 60,
                           ahora=int(time.time()) - 7200),
        "firma_ajena": emitir(ajena, "admin-sim-1", ["AUDITORIAS:POST", "AUDITORIAS:GET"], ["usuarios"], vida_s),
        "audiencia_incorrecta": emitir(privada, "admin-sim-1", ["AUDITORIAS:POST"], ["usuarios"], vida_s,
                                       audiencia="prestamos"),
        "emisor_incorrecto": emitir(privada, "admin-sim-1", ["AUDITORIAS:POST"], ["usuarios"], vida_s,
                                    emisor="urn:otro-emisor"),
        "sin_permiso_get": emisores["usuarios"]["admin-sim-1"],     # solo AUDITORIAS:POST
        "sin_permiso_post": lector,                                  # solo AUDITORIAS:GET
    }
    escribir("tokens-negativos.json", negativos)
    escribir("credenciales.json", {   # formato de carga/credenciales.example.json (Emiliano)
        "_nota": "GENERADO por simuladores/tokens.py: tokens de PRUEBA del emisor simulado. No versionar.",
        "emisores": {m: [{"actor_id": a, "token": t} for a, t in tokens.items()] for m, tokens in emisores.items()},
        "lectores": [{"actor_id": LECTOR, "token": lector}],
    })
    (directorio / "api.env").write_text(
        "# Verificación JWT de Auditorías contra el emisor SIMULADO (solo entorno aislado).\n"
        "AUDITS_JWT_ALGORITHM=RS256\n"
        f"AUDITS_JWT_ISSUER={EMISOR_SIMULADO}\n"
        f"AUDITS_JWT_AUDIENCE={AUDIENCIA}\n"
        f"AUDITS_JWT_PUBLIC_KEY_FILE={publica_ruta.resolve().as_posix()}\n",
        encoding="utf-8",
    )
    return {"directorio": str(directorio), "vida_s": vida_s, "actores": ACTORES, "lector": LECTOR}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="comando", required=True)
    p_claves = sub.add_parser("claves", help="genera el par RSA de prueba")
    p_claves.add_argument("--dir", type=Path, required=True)
    p_claves.add_argument("--forzar", action="store_true")
    p_emitir = sub.add_parser("emitir", help="imprime un token de prueba")
    p_emitir.add_argument("--dir", type=Path, required=True)
    p_emitir.add_argument("--sub", required=True)
    p_emitir.add_argument("--permisos", default="")
    p_emitir.add_argument("--modulos", default="")
    p_emitir.add_argument("--vida", type=int, default=3600)
    p_paquete = sub.add_parser("paquete", help="genera todos los tokens de los escenarios")
    p_paquete.add_argument("--dir", type=Path, required=True)
    p_paquete.add_argument("--vida", type=int, default=8 * 3600)
    args = parser.parse_args(argv)

    if args.comando == "claves":
        privada, publica = generar_claves(args.dir, args.forzar)
        print(f"Claves de PRUEBA en {args.dir} (no versionar la privada)")
    elif args.comando == "emitir":
        privada, _ = generar_claves(args.dir)
        separar = lambda texto: [x for x in texto.split(",") if x]  # noqa: E731
        print(emitir(privada.read_text(), args.sub, separar(args.permisos), separar(args.modulos), args.vida))
    else:
        resumen = paquete(args.dir, args.vida)
        print(json.dumps(resumen, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
