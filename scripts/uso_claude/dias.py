"""Consumo por día: % de las barras semanales (suma de subidas entre fotos) y tokens
de las conversaciones de Claude Code guardadas en esta Mac (lectura incremental)."""
import os, json, glob, datetime

BASE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(BASE, 'tokens_cache.json')
PROYECTOS = os.path.expanduser('~/.claude/projects')
DIAS_MAX = 400


def _local_date(ts):
    """'2026-12-19T22:46' (hora local) o ISO UTC con Z -> 'YYYY-MM-DD' local."""
    try:
        d = datetime.datetime.fromisoformat(ts.replace('Z', '+00:00'))
    except ValueError:
        return None
    if d.tzinfo is not None:
        d = d.astimezone()
    return d.date().isoformat()


def consumo_por_dia(lineas):
    """lineas: fotos {'t', clave: pct, 'r': {clave: iso_reinicio}} en orden.
    El consumo de un día es la suma de lo que subió cada barra entre fotos consecutivas
    (la subida se anota en el día de la foto nueva). Si la barra baja y ya pasó su hora
    de reinicio, lo consumido es el valor nuevo (arrancó de 0). Una baja sin reinicio es
    una lectura rara: se ignora y se conserva la referencia anterior."""
    dias, base, reinicio, primero = {}, {}, {}, {}
    for x in lineas:
        t = x.get('t')
        dia = _local_date(t or '')
        if not dia:
            continue
        for k, v in x.items():
            if k in ('t', 'r') or not isinstance(v, (int, float)) or k.startswith('Current session'):
                continue
            v = int(v)
            primero.setdefault(k, dia)
            d = dias.setdefault(dia, {})
            if k not in base:
                base[k] = v
                d.setdefault(k, 0)
            elif v >= base[k]:
                d[k] = d.get(k, 0) + v - base[k]
                base[k] = v
            else:
                r = reinicio.get(k)
                reinicio_paso = r and t >= r[:16]
                if reinicio_paso or base[k] - v >= 20:
                    d[k] = d.get(k, 0) + v
                    base[k] = v
                else:
                    d.setdefault(k, 0)
            nuevo_r = (x.get('r') or {}).get(k)
            if nuevo_r:
                reinicio[k] = nuevo_r
    return dias


def tokens_por_dia():
    """Suma tokens por día local de ~/.claude/projects/**/*.jsonl, leyendo sólo lo nuevo."""
    try:
        cache = json.load(open(CACHE))
    except Exception:
        cache = {}
    archivos = cache.setdefault('archivos', {})
    dias = cache.setdefault('dias', {})
    vistos = set(cache.get('vistos', []))
    nuevos_vistos = []
    for ruta in glob.glob(os.path.join(PROYECTOS, '**', '*.jsonl'), recursive=True):
        try:
            tam = os.path.getsize(ruta)
        except OSError:
            continue
        info = archivos.get(ruta) or {'pos': 0}
        if tam < info['pos']:
            info = {'pos': 0}
        if tam == info['pos']:
            archivos[ruta] = info
            continue
        with open(ruta, 'rb') as f:
            f.seek(info['pos'])
            datos = f.read()
        fin = datos.rfind(b'\n') + 1
        for linea in datos[:fin].splitlines():
            if b'"usage"' not in linea:
                continue
            try:
                x = json.loads(linea)
            except ValueError:
                continue
            m = x.get('message') or {}
            u = m.get('usage')
            if not isinstance(u, dict) or m.get('role') != 'assistant':
                continue
            clave = f"{m.get('id')}:{x.get('requestId')}"
            if clave in vistos:
                continue
            vistos.add(clave)
            nuevos_vistos.append(clave)
            dia = _local_date(x.get('timestamp') or '')
            if not dia:
                continue
            d = dias.setdefault(dia, {'entrada': 0, 'salida': 0, 'cache_escritura': 0, 'cache_lectura': 0})
            d['entrada'] += int(u.get('input_tokens') or 0)
            d['salida'] += int(u.get('output_tokens') or 0)
            d['cache_escritura'] += int(u.get('cache_creation_input_tokens') or 0)
            d['cache_lectura'] += int(u.get('cache_read_input_tokens') or 0)
        info['pos'] += fin
        archivos[ruta] = info
    # Los mensajes se repiten en el mismo archivo y en copias de sesiones; con los últimos
    # 200 000 alcanza para no contarlos dos veces sin que el caché crezca sin fin.
    cache['vistos'] = (cache.get('vistos', []) + nuevos_vistos)[-200000:]
    corte = (datetime.date.today() - datetime.timedelta(days=DIAS_MAX)).isoformat()
    cache['dias'] = {k: v for k, v in dias.items() if k >= corte}
    tmp = CACHE + '.tmp'
    json.dump(cache, open(tmp, 'w')); os.replace(tmp, CACHE)
    return cache['dias']


def resumen_dias(lineas, con_tokens=True):
    pct = consumo_por_dia(lineas)
    tok = {}
    if con_tokens:
        try:
            tok = tokens_por_dia()
        except Exception:
            tok = {}
    corte = (datetime.date.today() - datetime.timedelta(days=DIAS_MAX)).isoformat()
    salida = []
    for dia in sorted(set(pct) | set(tok)):
        if dia < corte:
            continue
        e = {'fecha': dia}
        if dia in pct:
            e['consumo'] = pct[dia]
        if dia in tok:
            t = tok[dia]
            e['tokens'] = {**t, 'total': t['entrada'] + t['salida'] + t['cache_escritura']}
        salida.append(e)
    return salida
