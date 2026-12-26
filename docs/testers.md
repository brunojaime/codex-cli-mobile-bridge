# Aviso a testers por WhatsApp (25/12/2026)

Cuando una app nueva queda **publicada** en la prueba cerrada de Google Play, cada tester recibe por separado un mensaje
con el enlace para sumarse y una guía animada. Nadie tiene que acordarse.

```
Google Play (sólo lee, cada 15 min) → backend/app/testers/run.py → cola en testers.sqlite3
  → cuenta de WhatsApp de Codex en Batata (services/whatsapp_ingest/src/tester-notices.mjs) → tester
```

## Reglas

- **Sólo Bruno** (así arranca) o **Todos**. Lo cambia Bruno desde su teléfono, en «Testers». Un agente no puede ni debe. Batata lo vuelve a
  controlar: con «Sólo Bruno» rechaza cualquier otro número.
- Una vez por app y por persona. Repetir, reiniciar o subir otra versión no lo manda de nuevo.
- «Subida» o «en revisión» no alcanza: tiene que estar publicada. Después espera 2 h, porque el enlace puede tardar en andar.
- Los envíos automáticos salen de 9 a 21, de a uno y con pausas.
- Si no se sabe si salió, queda «No sé si le llegó» y no se repite solo. Reintentar usa el mismo id: WhatsApp no lo muestra dos veces.
- Polo, RD y SEA no se avisan nunca por acá. Tampoco lo que ya estaba publicado cuando se encendió, ni las apps `.dev` o `.qa`.
- A quien se agrega después no le sale nada solo: la app ofrece «Mandar a los que faltan».
- Batata no acepta un texto: sólo una app y una persona. El mensaje lo arma ella.

## Una app nueva

Alcanza con darla de alta en `~/mac-setup/apps.json` (paquete Android y nombre). Si usa un canal cerrado que no sea `alpha`, declararlo en
`testers.json`. Antes de publicar: que la cuenta de publicación tenga acceso y que la lista de verificadores esté tildada en ese canal.

## Dónde está cada cosa (nada de esto va al repo)

| Qué | Dónde |
|---|---|
| Configuración | `~/.config/codex-bridge/testers.json` (0600). Sin ella, este equipo no maneja testers |
| Personas y envíos | `~/.private/nienfos-testers/testers.sqlite3` |
| Correos de la lista de Google Play | `NIENFOS_TESTERS`, sólo lectura |
| Servicio | `testers` en `@nienfos/servicios` (sólo Mac) |
| Guía | Worker `nienfos-testers-dev`, en `packages/store-release/testers-guide` de nienfos-platform |

```json
{"correo_bruno": "…", "equipo": "batata", "apps": {"com.nienfos.ejemplo": {"nombre": "Ejemplo", "canales": ["alpha"]}}}
```

## Ver y apagar

- Ver, sin correos ni celulares: `scripts/testers.sh estado`.
- Apagar: `nienfos-servicios parar testers`. Lo pendiente queda guardado.
- Ensayo sin escribirle a nadie: `TESTERS_LAB_WHATSAPP`, `TESTERS_LAB_PLAY` y `TESTERS_LAB_SETTLE`; ver `tests/test_testers.py`.

## Batata

Su `index.mjs` tiene cambios que no están en este repo: no copiarlo encima. Lo de testers se suma con
`services/whatsapp_ingest/patches/testers-index.patch`; los demás archivos sí son iguales.
