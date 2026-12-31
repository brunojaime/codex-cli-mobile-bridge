#!/usr/bin/env python3
"""Lee /usage de Claude Code (sin pedir nada al modelo) y lo deja en USO-CLAUDE.md.
Abre `claude` en una terminal virtual, escribe /usage, lee las barras y cierra."""
import os, sys, pty, time, select, struct, fcntl, termios, re, signal, datetime, json
SALIDA = os.environ.get('USO_SALIDA', '/Users/brunojaime/Projects/nienfos-platform/USO-CLAUDE.md')
BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
TRABAJO = os.path.join(BASE, 'trabajo')          # carpeta neutra (ya confiada)
HISTORIAL = os.path.join(BASE, 'historial.jsonl')
ESTADO = os.environ.get('USO_ESTADO', os.path.join(BASE, 'estado.json'))
CLAUDE = os.path.expanduser('~/.local/bin/claude')
ANSI = re.compile(r'\x1b\[[0-9;?<>=]*[A-Za-z~]|\x1b\][^\x07\x1b]*(\x07|\x1b\\)|\x1b[()][A-Z0-9]|\x1b[=>78]')

def limpio(b):
    return re.sub(r'\s+', ' ', ANSI.sub(' ', b.decode('utf8', 'replace')))

CREDITOS = None

def capturar():
    pid, fd = pty.fork()
    if pid == 0:
        os.chdir(TRABAJO)
        os.environ['TERM'] = 'xterm-256color'
        for k in list(os.environ):
            if k.startswith('CLAUDE_CODE_') or k in ('CLAUDECODE', 'CLAUDE_PID', 'AI_AGENT', 'CLAUDE_EFFORT'):
                os.environ.pop(k)
        os.execv(CLAUDE, [CLAUDE])
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack('HHHH', 50, 140, 0, 0))
    st = {'buf': b'', 'vivo': True}
    def leer(t, hasta=None):
        fin = time.time() + t
        while time.time() < fin and st['vivo']:
            r, _, _ = select.select([fd], [], [], 0.3)
            if r:
                try: st['buf'] += os.read(fd, 65536)
                except OSError: st['vivo'] = False
            if hasta and hasta(limpio(st['buf'][-20000:])): return
    def enviar(b):
        if st['vivo']:
            try: os.write(fd, b)
            except OSError: st['vivo'] = False
    try:
        leer(10, lambda s: '❯' in s[-600:])
        leer(2)
        for _ in range(6):  # pasar avisos y diálogos de inicio
            t = limpio(st['buf'][-4000:]).replace(' ', '')
            if 'trustthisfolder' in t[-500:]:
                enviar(b'\x1b[B'); time.sleep(0.4); enviar(b'\r'); leer(5)
            elif 'Esctoclose' in t[-300:] or 'Esctocancel' in t[-300:]:
                enviar(b'\x1b'); leer(3)
            elif 'PressEnter' in t[-300:] or 'textstyle' in t[-800:]:
                enviar(b'\r'); leer(4)
            else:
                break
        inicio = len(st['buf'])
        for ch in '/usage': enviar(ch.encode()); time.sleep(0.08)
        time.sleep(0.8); enviar(b'\r')
        leer(25, lambda s: s.count('% used') >= 2 and 'Resets' in s)
        leer(3)
        global CREDITOS
        texto = limpio(st['buf'][inicio:])
        m = re.search(r'Usage credits are (on|off)', texto)   # Consumo extra pago: si estuviera encendido, el regulador no arranca nada.
        CREDITOS = m.group(1) if m else None
        return texto
    finally:
        enviar(b'\x1b'); time.sleep(0.4); enviar(b'\x03'); time.sleep(0.3); enviar(b'\x03'); time.sleep(0.8)
        try: os.kill(pid, signal.SIGKILL)
        except ProcessLookupError: pass
        try: os.close(fd)
        except OSError: pass
        for _ in range(20):
            try:
                if os.waitpid(pid, os.WNOHANG)[0]: break
            except ChildProcessError: break
            time.sleep(0.25)

def interpretar(s):
    barras = {}
    for m in re.finditer(r'(Current (?:session|week)(?: \([^)]+\))?)[^%]{0,400}?(\d+)% used(?:[^R]{0,80}?(Resets [^)]*\)))?', s):
        barras[m.group(1)] = {'pct': int(m.group(2)), 'reinicio': m.group(3) or ''}
    return barras

NOMBRES = {'Current session': 'Sesión (5 h)', 'Current week (all models)': 'Semana, todos los modelos'}
def nombre(k):
    if k in NOMBRES: return NOMBRES[k]
    m = re.match(r'Current week \((.+)\)', k)
    return f'Semana, {m.group(1)}' if m else k

MESES = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
MESES_ES = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic']
# 'Resets Dec 24 at 2am (Zona)', 'Resets Jan 7, 2027 at 2am (Zona)' (con año desde fin de 2026) o 'Resets 7:30pm (Zona)'.
REINICIO = re.compile(r'Resets\s+(?:(' + '|'.join(MESES) + r')[a-z]*\.?\s+(\d{1,2})(?:\s*,\s*(\d{4}))?\s*,?\s+(?:at\s+)?)?'
                      r'(\d{1,2})(?::(\d\d))?\s*(am|pm)(?:\s*\(([^)]+)\))?', re.I)

def partes_reinicio(r):
    m = REINICIO.match(r or '')
    if not m: return None
    mes, dia, anio, hh, mm, ap, zona = m.groups()
    return (MESES.index(mes.title()) + 1 if mes else None, int(dia) if dia else None, int(anio) if anio else None,
            int(hh) % 12 + (12 if ap.lower() == 'pm' else 0), int(mm or 0), zona)

def reinicio_es(r):
    p = partes_reinicio(r)
    if not p or not p[0]: return r
    return f'se reinicia el {p[1]} {MESES_ES[p[0] - 1]} a las {p[3]:02d}:{p[4]:02d}'

def reinicio_iso(r, ahora):
    """El texto de la pantalla -> ISO con zona. Sin año, vale el año que deja la fecha más cerca de hoy (cruce de diciembre a enero)."""
    from zoneinfo import ZoneInfo
    p = partes_reinicio(r)
    if not p: return None
    mes, dia, anio, hh, mm, zona = p
    try: hoy = ahora.astimezone(ZoneInfo(zona))
    except Exception: hoy = ahora.astimezone()
    if not mes:
        d = hoy.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if d < hoy: d += datetime.timedelta(days=1)
        return d.isoformat(timespec='minutes')
    opciones = []
    for a in ([anio] if anio else [hoy.year - 1, hoy.year, hoy.year + 1]):
        try: opciones.append(datetime.datetime(a, mes, dia, hh, mm, tzinfo=hoy.tzinfo))
        except ValueError: pass                      # 29 de febrero en un año que no lo tiene.
    return min(opciones, key=lambda d: abs(d - hoy)).isoformat(timespec='minutes') if opciones else None

def escribir_estado(barras, error=''):
    ahora = datetime.datetime.now().astimezone()
    previo = {}
    if os.path.exists(ESTADO):
        try: previo = json.load(open(ESTADO))
        except Exception: previo = {}
    historia, todas = [], []
    if os.path.exists(HISTORIAL):
        corte = (ahora - datetime.timedelta(days=7)).replace(tzinfo=None).isoformat(timespec='minutes')
        for l in open(HISTORIAL).read().splitlines():
            try:
                x = json.loads(l)
                todas.append(x)
                if x['t'] >= corte: historia.append({k: v for k, v in x.items() if k != 'r'})
            except Exception: pass
    if barras:
        datos = {'actualizado': ahora.isoformat(timespec='seconds'),
                 'barras': [{'clave': k, 'nombre': nombre(k), 'porcentaje': v['pct'],
                             'reinicia': reinicio_iso(v['reinicio'], ahora), 'reinicio_texto': v['reinicio']}
                            for k, v in barras.items()]}
    else:
        datos = {k: previo.get(k) for k in ('actualizado', 'barras')}
    datos['creditos'] = CREDITOS if barras else previo.get('creditos')
    datos.update({'ultimo_intento': ahora.isoformat(timespec='seconds'), 'error': error or None,
                  'cada_minutos': 5, 'historia': historia})
    try:
        import dias
        datos['dias'] = dias.resumen_dias(todas)
    except Exception as e:
        datos['dias'] = previo.get('dias') or []
        datos['dias_error'] = str(e)
    open(ESTADO + '.tmp', 'w').write(json.dumps(datos, ensure_ascii=False)); os.replace(ESTADO + '.tmp', ESTADO)

def barra(p):
    n = round(p / 5); return '█' * n + '░' * (20 - n)

def main():
    ahora = datetime.datetime.now().strftime('%d/%m %H:%M')
    try:
        barras = interpretar(capturar())
    except Exception as e:
        barras, err = {}, str(e)
    else:
        err = ''
    if not barras:
        previo = open(SALIDA).read() if os.path.exists(SALIDA) else ''
        previo = re.sub(r'\n> ⚠.*', '', previo)
        escribir_estado({}, err or 'sin barras')
        aviso = f'\n> ⚠ {ahora}: no pude leer /usage ({err or "sin barras"}); muestro el último dato.\n'
        open(SALIDA + '.tmp', 'w').write(previo.rstrip() + '\n' + aviso); os.replace(SALIDA + '.tmp', SALIDA)
        sys.exit(1)
    with open(HISTORIAL, 'a') as h:
        ahora_dt = datetime.datetime.now().astimezone()
        reinicios = {k: reinicio_iso(v['reinicio'], ahora_dt) for k, v in barras.items() if v['reinicio']}
        h.write(json.dumps({'t': datetime.datetime.now().isoformat(timespec='minutes'), **{k: v['pct'] for k, v in barras.items()},
                            'r': {k: v for k, v in reinicios.items() if v}}) + '\n')
    escribir_estado(barras)
    lineas = [f'# Uso de Claude Code', '', f'Actualizado: **{ahora}** · se renueva cada 5 min · sin usar el modelo', '']
    for k, v in barras.items():
        lineas += [f'**{nombre(k)}: {v["pct"]}%**  ', f'`{barra(v["pct"])}`  ', f'{reinicio_es(v["reinicio"])}', '']
    open(SALIDA + '.tmp', 'w').write('\n'.join(lineas)); os.replace(SALIDA + '.tmp', SALIDA)
    print(json.dumps(barras, ensure_ascii=False))

if __name__ == '__main__':
    main()
