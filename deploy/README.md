# Despliegue del backend en AWS (EC2 + Docker)

El backend corre en una VPS con tres contenedores (`deploy/compose.yml`):

| Servicio | Qué hace |
|---|---|
| `backend` | La API (FastAPI + LangGraph). Sin puertos públicos. **Un solo proceso**: los vigías, las cachés y SQLite asumen una instancia. |
| `caddy` | HTTPS automático (Let's Encrypt) en `https://biagent.duckdns.org` y proxy al backend. |
| `duckdns` | Mantiene `biagent.duckdns.org` apuntando a la IP pública de la VPS. |

Los datos (una carpeta por persona, la base de control de sesiones y las llaves) viven en el volumen `banca-agentica_datos`. **No lo borres**: perderías las sesiones y el historial de todas las personas.

## 1. La instancia en AWS

1. **EC2 → Lanzar instancia**
   - Imagen: Ubuntu Server 24.04 LTS (x86_64).
   - Tipo: `t3.small` (2 GB de RAM) alcanza: el LLM es Gemini en la nube.
   - Disco: 20 GB.
   - Par de claves: crea uno y guarda el `.pem`.
2. **Grupo de seguridad** (reglas de entrada):

   | Puerto | Origen | Para qué |
   |---|---|---|
   | 22 (SSH) | **Solo tu IP** | Administrar |
   | 80 (HTTP) | 0.0.0.0/0 | Let's Encrypt y redirección a HTTPS |
   | 443 (HTTPS, TCP y UDP) | 0.0.0.0/0 | La API |

   El 8000 **no** se abre: el backend solo es accesible a través de Caddy.
3. **IP elástica** (recomendado): EC2 → IP elásticas → asignar y asociar a la instancia. Así la IP no cambia al reiniciar (el contenedor de DuckDNS igual la actualizaría).

## 2. El dominio

En [duckdns.org](https://www.duckdns.org), pon la IP pública de la instancia en `biagent` y guarda. Comprueba:

```bash
nslookup biagent.duckdns.org      # debe devolver la IP de la VPS
```

## 3. Preparar la VPS

```bash
ssh -i tu-clave.pem ubuntu@biagent.duckdns.org

# Docker (repositorio oficial)
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker ubuntu && newgrp docker
docker compose version
```

## 4. Código y configuración

```bash
git clone https://github.com/KendoTMJJ/banca_agentica.git
cd banca_agentica/deploy
cp .env.example .env
nano .env
```

Completa en `deploy/.env`:

- `DUCKDNS_TOKEN`: el token de tu cuenta de DuckDNS.
- `CORREO_ACME`: tu correo (avisos de Let's Encrypt).
- `SESION_CLAVE`: genérala así y **guárdala también fuera del servidor**:
  ```bash
  docker run --rm python:3.13-slim sh -c "pip -q install cryptography && python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'"
  ```
- `CORS_ORIGENES`: la URL **https** donde quede el frontend.
- `GOOGLE_API_KEY`: la clave de Gemini.

Protege el archivo: `chmod 600 .env`.

## 5. Levantar

```bash
docker compose up -d --build
docker compose ps                 # backend "healthy", caddy y duckdns "running"
docker compose logs -f caddy      # debe obtener el certificado de biagent.duckdns.org
```

Comprueba desde tu computador:

```bash
curl https://biagent.duckdns.org/salud
# {"estado":"ok", ..., "auth_modo":"belo", "belo_modo":"mcp", ...}
curl -i https://biagent.duckdns.org/reglas
# 401: sin sesión no hay acceso a datos
```

## 6. El frontend

En el despliegue del frontend:

```
VITE_API_URL=https://biagent.duckdns.org
```

Y en `deploy/.env` del backend, `CORS_ORIGENES` con la URL del frontend. Después de cambiar el `.env`:

```bash
docker compose up -d              # recrea el backend con la configuración nueva
```

## Operación

| Tarea | Comando (en `deploy/`) |
|---|---|
| Actualizar a la última versión | `git pull && docker compose up -d --build` |
| Ver logs del backend | `docker compose logs -f backend` |
| Reiniciar | `docker compose restart backend` |
| Respaldo de los datos | `docker run --rm -v banca-agentica_datos:/datos -v "$PWD":/respaldo alpine tar czf /respaldo/datos-$(date +%F).tgz -C /datos .` |
| Restaurar un respaldo | `docker compose down && docker run --rm -v banca-agentica_datos:/datos -v "$PWD":/respaldo alpine sh -c "rm -rf /datos/* && tar xzf /respaldo/datos-AAAA-MM-DD.tgz -C /datos" && docker compose up -d` |

## Seguridad

- `deploy/.env` nunca va al repo (`.gitignore`). Contiene la clave de cifrado de las delegaciones de Belo y la de Gemini.
- Si se pierde `SESION_CLAVE`, las delegaciones guardadas no se pueden leer: todas las personas tienen que volver a iniciar sesión (sus datos no se pierden).
- La documentación interactiva (`/docs`) no se publica en producción.
- El backend corre como usuario sin privilegios dentro del contenedor.
