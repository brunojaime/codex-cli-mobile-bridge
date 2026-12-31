# Lo que Bruno tuvo que repetir

Medición del 1 al 31/12/2026, leyendo los mensajes por la API del Bridge. Acá quedan sólo cantidades: ningún mensaje suyo.
Idea: [You already told me](https://vanja.io/you-already-told-me/) (ficha `3dd6bd7cd2c9` del radar). No se copió código.

2.420 mensajes escritos o dictados por él, sin los automáticos. Un filtro de palabras separó los candidatos y se agruparon leyéndolos, una
sola pasada: son números aproximados y un piso, no un total.

| Familia | Veces | ¿La decide un programa? |
|---|---|---|
| No se entendió lo que le explicó el agente | 36 | No: hay que leer y juzgar |
| Tuvo que pedir el enlace de algo | 32, 4 de ellas como queja | **Sí, una parte** |
| «Hacelo vos», «ya tenés permiso» | 8 | No; ya son permisos permanentes desde el 16 y el 23/12 |
| Le hablaron de otro tema | 4 | No |

Son 80, 76 sin contar la primera vez de cada familia. Si del enlace se cuentan sólo las quejas, 52 y 48.

## El control

`backend/app/novelties/links.py`, sin modelo: la respuesta manda a Bruno a mirar, abrir o probar algo y no trae ninguna dirección.

- **Causa:** las reglas para cuando él lee pedían enlazar informes, pero no decían nada de la dirección de lo publicado. Ahora sí.
- **Resultado de una ejecución** sin dirección: el rol recibe el aviso junto con el resultado, antes de contárselo.
- **Respuesta de un rol** sin dirección: se le avisa en el turno siguiente, sólo si Bruno está leyendo. Hablando no se dictan direcciones.
- No frena ningún turno ni manda nada. En la fuente, frenar cada turno habría cortado el 90 % de los que cambiaban algo.

## Cuánto acierta

| Respuestas | Alarmas | Correctas |
|---|---|---|
| Diciembre, Mac: 3.005 (con éstas se ajustó) | 7 | 6 |
| Reserva, Batata, 15/10 al 31/12: 3.403 | 1 | 0: prometía publicarlo después. Se corrigió, así que ya no es reserva |

**Ve poco:** sólo 2 de los 32 pedidos de enlace venían justo después de una alarma. En los demás, la respuesta anterior no lo mandaba a mirar
nada, o él pidió el enlace de otra cosa. Lo que puede bajar el resto es la regla nueva, y eso todavía no está medido.

**Para saber si sirvió:** a los 30 días de instalado, contar de nuevo los pedidos de enlace. Si siguen cerca de 32, sacar el control.

**Volver atrás:** revertir el commit. No guarda datos ni agrega configuración.
