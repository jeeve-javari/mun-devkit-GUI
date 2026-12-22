# La pantalla frontal

[English](front-display.md) · **Español**

Una consola MUN puede tener un pequeño panel en el frontal, junto a la
pantalla: 256 por 64 píxeles, cada uno con dieciséis niveles de gris. Un
juego puede poner imágenes en él mientras se juega: una puntuación, una
cuenta atrás, un mapa, una pista que la pantalla principal no da.

Es **experimental** en MUN OS, y por tanto también aquí: lo que sigue
puede cambiar con él. La
[página](https://github.com/Play-MUN/mun-os/blob/dev/docs/front-display.md)
de MUN OS es la referencia del panel y del protocolo que habla un juego.

Esta página cubre lo que el devkit hace hoy: un proyecto puede decir que
su juego usa el panel, y `mdk check` y `mdk pack` llevan esa declaración
al paquete del juego, un cliente en C dibuja en el panel, y `mdk sim` da
al juego uno simulado; el adaptador de Godot 4 también dibuja en él. Más
ejemplos y el adaptador de Godot 3 vienen después.

## El panel es un extra

Todo en él es opcional, para el juego y para la consola:

- Una consola puede no tener panel. El jugador puede apagarlo. Se duerme,
  y atenúa una imagen que no cambia.
- Ningún juego fija su brillo ni lo despierta. Ambas cosas las decide la
  consola.
- Una imagen que el juego envía puede no verse nunca, y al juego no se le
  dice.
- Un juego debe jugarse igual sin el panel, cuando está ocupado y cuando
  desaparece en mitad de una sesión.

Así que úsalo para lo que añade al juego, nunca para algo que el jugador
necesita.

## Decir que el juego lo usa

En `mun-project.toml`:

```toml
[front_display]
api = "mun-display/1"
```

Esa es toda la tabla. Una consola solo da el panel a un juego cuyo
paquete lo declara; un juego que no lo declara arranca sin él.

`mdk check` lo dice entonces:

```
panel    front display mun-display/1 (experimental): 256 x 64, 16 levels; a console may have none
```

y `mdk pack` escribe la declaración en el paquete, lo relee y comprueba
que una consola lee de él la misma API. El registro que acompaña al
paquete la lleva como `card.front_display`.

Tres cosas que conviene saber:

- **La declaración forma parte de la edición del juego.** Está en el
  manifiesto del paquete, y la edición nombra el manifiesto con el resto
  del juego. El mismo juego con y sin la tabla son dos ediciones. Decídelo
  antes de distribuir, no entre dos copias de una misma versión.
- **Un proyecto sin la tabla se empaqueta exactamente como antes.** A un
  juego que no usa el panel no se le pide nada sobre él.
- **Hace falta un MUN OS que tenga el panel** (desde v0.1.0-dev.6). Con
  v0.1.0-dev.5 se rechaza un proyecto que declara la tabla, y no se hace
  ningún paquete sin lo que el proyecto declara.

## Dibujar en él

El cliente son dos archivos junto a `mun.h`: `client/c/mun_display.h` y
`mun_display.c`. Compila `mun_display.c` dentro del juego. Es del propio
devkit, escrito a partir de la página de MUN OS, y experimental como el
panel.

```c
#include "mun_display.h"

mun_display *panel = NULL;
mun_display_open(&panel);                  /* once; with no panel, every call below does nothing */

uint8_t picture[MUN_DISPLAY_PICTURE_BYTES];    /* 256 x 64, one byte a pixel: 0 dark, 255 full */
draw_score(picture, score);
mun_display_show(panel, picture, 2000);    /* up for 2 s at most, unless a newer one comes */

mun_display_clear(panel);                  /* take it down */
mun_display_close(panel);
```

Eso es todo. Las reglas que permiten llamarlo desde el bucle que dibuja:

- **Un juego nunca pregunta si hay panel.** Sin él (una consola que no lo
  tiene, un editor, un panel que desapareció) cada llamada devuelve
  `MUN_UNAVAILABLE` y no hace nada. Los estados son para un juego que
  quiera decir algo en su registro; ninguno necesita tratamiento.
- **Nada espera.** `mun_display_open` da al panel una décima de segundo,
  más o menos, para responder, una sola vez. Las demás llamadas entregan
  su imagen o la descartan, al momento. `MUN_BUSY` significa descartada:
  envía la siguiente cuando toque.
- **Envía de nuevo, y da una caducidad.** `MUN_OK` significa entregada,
  nunca vista. Una imagen no se repone después de que el panel entre en
  reposo, así que un juego que la quiere visible la vuelve a enviar (una
  vez por segundo sobra para una que no cambia). La caducidad retira la
  imagen si el juego se cuelga; 0 significa «hasta que se sustituya», y
  la deja ahí.
- **Enviar más rápido de lo que el panel muestra no aporta nada.**
  Muestra `mun_display_rate(panel)` imágenes por segundo (30), y una
  imagen más reciente sustituye a la que aún no se mostró.
- **Un panel que desaparece no vuelve hasta la sesión siguiente.** El
  cliente no se conecta de nuevo, y el juego sigue.
- **Un panel por sesión.** Un segundo `mun_display_open` mientras hay uno
  abierto no obtiene panel; el primero no sufre.
- El nivel de un píxel es su valor dividido entre 16.
  `mun_display_show_levels` acepta una imagen ya empaquetada como la
  tiene el panel, dos píxeles por byte.

`client/c/mun_display.h` documenta cada llamada y cada estado.

### En Godot 4

La compilación de Godot 4 para MUN lleva el mismo cliente dentro, y el
adaptador (`engines/godot/addons/mun`) lo pone al alcance de los scripts:

```gdscript
var panel := Mun.front_display()            # Mun is the adapter's autoload
panel.open()                                # once; with no panel, every call below does nothing

var picture := PackedByteArray()
picture.resize(256 * 64)                    # one byte a pixel: 0 dark, 255 full
draw_score(picture, score)
panel.show(picture, 2000)                   # "ok", "busy" or "unavailable"

panel.clear()                               # take it down
panel.close()
```

Las llamadas son las del cliente, con las mismas reglas, y cada una
responde con una palabra: `"ok"`, `"busy"`, `"unavailable"`, `"argument"`
(una imagen de tamaño equivocado o una caducidad fuera de rango: no se
envió nada), `"protocol"` o `"no_memory"`. `show_levels` acepta la
disposición propia del panel, 8.192 bytes. En otra compilación del motor
(el editor, una exportación de escritorio) el objeto hace las mismas
comprobaciones de sus argumentos y responde `"unavailable"` al resto, así
que el juego no necesita ninguna prueba propia. La guía del motor tiene
[más](../engines/godot/README.md#the-front-display).

### La primera imagen: `samples/panel-ramp`

Los dieciséis niveles del panel en dieciséis bandas, y debajo la cuenta
de los segundos que lleva en marcha, con dígitos propios: la imagen para
juzgar un panel, en cien líneas. No dibuja nada en la pantalla principal.

```sh
./mdk build --project samples/panel-ramp
./mdk sim   --project samples/panel-ramp --container --front-display build/panel \
            --env MUN_PANEL_RAMP_SECONDS=5
```

Sale por sí mismo tras los cinco segundos pedidos (sin la variable sigue
hasta que se le detiene), y la ejecución nombra la carpeta de sus
imágenes: `/work` es ahí la carpeta del proyecto, así que las de la
primera ejecución están en `samples/panel-ramp/build/panel/run-0001/`.
Luego ejecútalo con `--front-display-state absent`, `busy`, `lost` y `asleep`:
se ejecuta igual en todos, que es lo único que un juego le debe al panel.

### Una escena: `samples/panel-sonar`

Un haz barre el agua por delante, A envía un pulso, y lo que cualquiera
de los dos alcanza se muestra un momento junto con la distancia a lo más
cercano a la vista. Tiene la forma de un juego que usa bien el panel:

- **El juego está en `sonar.c`, que no sabe nada de pantallas.** Avanza
  en pasos de una sesentava de segundo, y ahí se decide lo que alcanza
  un pulso. `make -C samples/panel-sonar test` prueba sus reglas en
  cualquier ordenador: un pulso alcanza un contacto quieto a 34 píxeles
  en su paso 26, a 170 m, se dibuje o se descarte lo que sea.
- **La misma imagen va al panel y, ampliada, a la pantalla principal.**
  Sin panel, o con él apagado, ocupado o desaparecido, no falta nada del
  juego.
- **Al panel se le envía una imagen treinta veces por segundo**, cada
  una con una caducidad de un segundo. Que llegue o no, no cambia nada
  en el juego.

```sh
./mdk build --project samples/panel-sonar
./mdk sim   --project samples/panel-sonar --container --front-display build/panel \
            --env MUN_SONAR_HEADLESS=1 --env MUN_SONAR_STEPS=300 --env MUN_SONAR_PRESSES=1,60
```

Así se ejecuta como en las pruebas, sin ventana: trescientos pasos, con
A pulsado en el primero y en el sexagésimo. Su dibujo en la pantalla
principal necesita una consola o un escritorio con OpenGL, y todavía no
se ha probado en una consola. [Qué se ha probado, y dónde](compatibility.es.md#la-pantalla-frontal-qué-se-ha-probado-y-dónde)
recoge lo demás.

### Escenas a las que responde el jugador: `samples/panel-lock` y `samples/panel-terminal`

Cerradura y Clave: una cerradura que forzar y una terminal bloqueada, las
dos jugadas en el panel con el mando. Conservan la forma del sonar (las
reglas en un fichero que no sabe nada de pantallas, pasos de una
sesentava de segundo, la misma imagen en el panel y, ampliada, en la
pantalla principal) y añaden lo que necesita una escena que espera al
jugador:

- **La cerradura está en `lock.c`.** Izquierda y derecha apuntan una
  ganzúa alrededor de la cara de la cerradura, y A mantenido la gira: del
  todo solo con la ganzúa a menos de 0,1 radianes de su punto, en parte
  más cerca de 0,8, y nada más lejos. En su punto, un cuarto de vuelta
  lleva 40 pasos. Se abre una vez, y la siguiente cerradura solo gira con
  una pulsación hecha para ella: una que siga mantenida de la anterior no
  cuenta.
- **Un juego que pierde al jugador suelta.** Cuando su ventana pierde el
  foco o el mando desaparece, la cerradura se suelta como si se soltara
  A: nunca se abre con una pulsación que nadie está haciendo.
- **Dos maneras de jugarla.** X hace que A empiece y pare el giro con una
  pulsación en vez de mantenerlo, e Y apunta más despacio: 0,02 radianes
  por pulsación en vez de 0,05.
- **Un panel que se va se comunica una vez, y la partida sigue.** La
  pantalla principal tiene todo lo que tenía el panel, así que una
  cerradura a medio girar o una ronda a medio jugar se terminan en ella.
  En una comprobación, la letra de entrada `p` espera hasta que el
  simulador ha retirado el panel (`--front-display-state lost` lo retira
  en cuanto el juego dice que está listo); las pruebas lo retiran a mitad
  de un giro y de una ronda, y cada imagen dibujada después es la que
  recibió un panel en la misma partida.
- **La terminal está en `terminal.c`.** Ocho palabras en dos columnas, una
  de ellas la contraseña. La cruceta mueve la elección (arriba y abajo
  dando la vuelta a una columna, izquierda y derecha de una a otra), A
  prueba la palabra, y la respuesta es cuántas de sus letras están en su
  sitio. Una palabra probada otra vez no cuesta nada; cuatro palabras
  distintas equivocadas la bloquean, y la contraseña la abre en cualquier
  intento, también el cuarto. El resultado de cada ronda se comunica una
  vez.
- **Las palabras son del juego.** Hay una lista por idioma, y
  `terminal_problem` rechaza la que no se puede jugar y dice por qué: no
  son ocho palabras distintas de una misma longitud, la contraseña no
  está entre ellas, o hay una letra que la terminal no sabe escribir.

`make -C samples/panel-lock test` y `make -C samples/panel-terminal test`
prueban sus reglas en cualquier ordenador.

```sh
./mdk build --project samples/panel-lock
./mdk sim   --project samples/panel-lock --container --front-display build/panel \
            --env MUN_LOCK_HEADLESS=1 --env MUN_LOCK_STEPS=240 --env MUN_LOCK_INPUT=1:r33,2:d
./mdk build --project samples/panel-terminal
./mdk sim   --project samples/panel-terminal --container --front-display build/panel \
            --env MUN_TERMINAL_HEADLESS=1 --env MUN_TERMINAL_STEPS=200 --env MUN_TERMINAL_LANGUAGE=es \
            --env MUN_TERMINAL_INPUT=1:r,2:a,3:a,4:l,5:d2,6:a,7:d,8:a,9:r,10:u,11:a
```

La primera orden apunta la ganzúa 33 pasos a la derecha, sobre el punto
de la primera cerradura, y mantiene A desde el segundo paso: la
cerradura se abre en el paso 41. La segunda juega una ronda en español,
cuya contraseña es *clave*: *clase*, probada dos veces por un solo
intento, saca 4 de 5, *cable* 2 y *llave* 4, y *clave* la abre en el
cuarto intento.

Se juegan en el idioma de la consola, `MUN_LANGUAGE` (`es` o `en`),
cuando la consola lo indica. La revisión de MUN OS con la que se comprueba
este devkit no lo hace, ni tampoco el simulador, y sin él se juegan en
inglés. `MUN_LOCK_LANGUAGE` y `MUN_TERMINAL_LANGUAGE` (`es` o `en`) eligen
en su lugar, para una comprobación. Su dibujo en la pantalla principal
solo se ha mirado con un renderizador por software, no en una consola.

## Qué se rechaza, y por qué

Todo con `E-FRONT-DISPLAY`, antes de hacer ningún paquete:

| | Por qué |
| --- | --- |
| Una `api` que MUN OS no conoce (`"mun-display/2"`, un error al teclear) | Una consola lo lee como si no hubiera declaración: el juego se jugaría sin el panel y nada diría por qué |
| Una clave que no sea `api` | MUN OS la ignora, lo que esconde una clave mal escrita. Ninguna clave fija el brillo ni despierta el panel: eso lo decide la consola |
| Una tabla sin `api`, o con una que no es texto | La propia regla de MUN OS la rechaza; se muestra su motivo |
| La tabla, con un MUN OS que no tiene panel | Sus consolas no dan ninguno a un juego |

## En el simulador

`mdk sim` da a un juego que declara el panel uno propio, en la ruta de
`MUN_DISPLAY_SOCKET`, que habla el protocolo de la página de MUN OS. Es
código del devkit, y las pruebas lo contrastan con el servicio de MUN OS:
los mismos mensajes aceptados y descartados, las mismas respuestas. A un
juego que no declara el panel no se le pide nada.

```sh
./mdk sim --container --front-display build/panel
```

```text
  front display: mun-display/1, experimental; the panel took 17 frame(s), 16 of them different
    pictures in /work/build/panel/run-0001: 16 written, each with a copy 4 times the size, and last.png, the one up at the end
    not shown here: a console's brightness, dimming, pixel shift and sleep
```

- **Hace falta Linux.** El socket del panel es de un tipo que macOS no
  tiene, así que allí usa `--container`. Sin él el juego se ejecuta
  igualmente, como en una consola sin panel, y la ejecución dice por qué;
  `--front-display` y `--front-display-state` se rechazan entonces en vez
  de ignorarse (`E-SIM-FRONT-DISPLAY`).
- **`--front-display DIR`** escribe cada imagen distinta que envía el
  juego como `0001.png`, `0002.png`, ... cada una con una copia cuatro
  veces mayor (`0001@4x.png`), en una carpeta propia de esta ejecución:
  `DIR/run-0001`, luego `DIR/run-0002` en la siguiente, y así. `DIR` debe
  estar dentro del proyecto. Nada de lo que ya hay en ella se borra ni se
  sustituye nunca, una ejecución que no envía ninguna imagen no crea
  nada, y se guardan como mucho 600 imágenes por sesión. `last.png` es la
  imagen que había cuando el juego terminó. Solo se escribe si había
  alguna: no tras un borrado, no cuando ya pasó la caducidad del último
  fotograma, no con el panel en reposo o desaparecido. La ejecución dice
  cuál, y `--json` lo trae en `front_display.up_at_the_end`.
- **`--front-display-state`** convierte la sesión en una que el juego
  también debe superar sin inmutarse:

  | Estado | Qué encuentra el juego |
  | --- | --- |
  | `present` (por defecto) | El panel responde al saludo y acepta fotogramas |
  | `absent` | No hay `MUN_DISPLAY_SOCKET`: una consola sin panel, o un juego que no lo declaró |
  | `busy` | El panel no lee nada: sin respuesta al saludo, y envíos que se bloquearían cuando el socket se llena. Un juego nunca debe esperarlo |
  | `lost` | El panel desaparece cuando el juego dice que está listo: los envíos fallan desde entonces, y el juego no tiene panel el resto de la sesión |
  | `asleep` | Los fotogramas se aceptan y no se muestra ninguno. Al juego no se le avisa, y nada falla: no es un panel perdido |

- **Lo que informa** sale de lo que la sesión contó: fotogramas aceptados
  y cuántos eran distintos, cuántos pueden haberse mostrado a los 30 por
  segundo del panel (un fotograma más reciente sustituye al que aún no se
  mostró, así que enviar más rápido no muestra nada más), mensajes que
  una consola descartaría y por qué, una segunda conexión (una sesión
  tiene una; la primera no sufre), un fotograma dejado sin caducidad.
  `--json` lo trae todo en `front_display`.
- **Lo que no muestra**: el brillo, la atenuación, los pequeños
  desplazamientos que una consola da a una imagen fija, y el reposo. Son
  de la consola, y ningún juego los controla.

Una sesión termina con estado 4 cuando la ejecución pidió algo que no se
hizo: `lost` con un juego que terminó antes de estar listo
(`E-SIM-NOT-DONE`), o imágenes que no se pudieron escribir.

`--env MUN_DISPLAY_SOCKET=...` se rechaza (`E-SIM-ENV`): esa variable la
pone la sesión, como en una consola.
