# MUN Devkit

[English](README.md) · **Español**

Este repositorio es **mun-devkit-GUI**: una interfaz de escritorio no
oficial para el [mun-devkit de Play MUN](https://github.com/Play-MUN/mun-devkit).
No es un producto oficial de Play MUN. El SDK, los contratos y los ejemplos
de abajo vienen de ese proyecto; la ventana está en [docs/gui.md](docs/gui.md).

[![Comprobaciones](https://github.com/Play-MUN/mun-devkit/actions/workflows/checks.yml/badge.svg?branch=main)](https://github.com/Play-MUN/mun-devkit/actions/workflows/checks.yml)
[![Licencia: Apache-2.0 y MIT-0](https://img.shields.io/badge/licencia-Apache--2.0%20%C2%B7%20MIT--0-blue)](docs/licensing.md)

Herramientas para hacer y portar juegos para MUN™: una herramienta de
ordenador (`mdk`), un pequeño cliente estático en C para lo que una consola
da a un juego, un simulador de sesión, y un ejemplo que va del código
fuente a la imagen que ejecuta una consola.

Un juego de MUN es un programa corriente de Linux para AArch64 que sigue
unos pocos contratos de [MUN OS](https://github.com/Play-MUN/mun-os): un
manifiesto que lo describe, un perfil de ejecución, datos en el entorno y
partidas que la consola le guarda. El devkit no sustituye ni envuelve esos
contratos. Reutiliza la herramienta y el validador del propio MUN OS para la
imagen del juego, de modo que una imagen que hace `mdk` es una que el código
de la consola ya ha leído.

Estas páginas llaman a un juego por su título, y al archivo con el que llega
a una consola por lo que es: el paquete del juego `build/NAME.mun` que
escribe `mdk pack` con un MUN OS que los lee, como v0.1.0-dev.6, la
revisión contra la que se comprueba este devkit; con v0.1.0-dev.5, la
imagen de disco `build/NAME.img`. El formato conserva sus nombres técnicos tal como los escribe MUN OS: la tabla
`[card]` de un manifiesto, `MUN_CARD_ID`, la herramienta `mun-card` y el
registro `NAME.card.json`.

## El proyecto

MUN es una consola de videojuegos independiente en desarrollo, concebida
para jugar sin conexión y ser dueño de tus juegos. La hace Play MUN:
[playmun.com](https://playmun.com). El devkit es uno de sus dos
repositorios abiertos:

| | |
| --- | --- |
| [MUN OS](https://github.com/Play-MUN/mun-os/blob/dev/README.es.md) | El sistema operativo abierto de la consola. Funciona en tu ordenador con QEMU, y un juego empaquetado con el devkit se ejecuta en él |
| [Running a game](https://github.com/Play-MUN/mun-os/blob/dev/docs/runtime.md) | La sesión que recibe un juego: su perfil de ejecución, su entorno, cómo termina (en inglés) |
| [Saves](https://github.com/Play-MUN/mun-os/blob/dev/docs/saves.md) | Qué es una partida guardada, el servicio que la escribe y cada código con que responde (en inglés) |
| [La imagen del juego](https://github.com/Play-MUN/mun-os/blob/dev/docs/game-cards.md) | Su formato, su manifiesto y la herramienta que la hace (`mun-card`) (en inglés) |
| [The library](https://github.com/Play-MUN/mun-os/blob/dev/docs/library.md) | Experimental en v0.1.0-dev.6: los paquetes de juego que se toman de la consola o de una microSD, su edición y dónde se guardan sus partidas (en inglés) |
| [Llevar un juego a MUN](https://github.com/Play-MUN/mun-os/blob/dev/docs/es/guides/port-a-game.md) | La guía del propio MUN OS para portar un juego, paso a paso |

Esas páginas son los contratos tal como están en la rama `dev` de MUN OS,
donde se prepara v0.1.0-dev.6; este repositorio los sigue y dice contra
qué revisión se comprobó (`mun-os.lock.json`).

## Estado

Temprano. Todo lo que se enumera aquí se ha visto en ordenadores (las
comprobaciones, el entorno de compilación, el simulador de sesión) y nada
en el hardware de una consola: la última columna dice para qué necesita
todavía cada parte una consola. **Disponible** sigue los contratos de la
revisión de MUN OS contra la que se comprueba este devkit
(`mun-os.lock.json`) y forma parte de las comprobaciones de cada pull
request.
**Beta** es la lectura temprana que el propio devkit hace de un perfil que
MUN OS aún no tiene: puede cambiar, y no se hace imagen del juego para él.

| Parte | Estado | Aún sin ver en una consola |
| --- | --- | --- |
| `mdk doctor`, `os`, `env`, `new`, `build`, `check`, `pack`, `sim` | **Disponible** en macOS (Apple Silicon) y en Linux ARM64 con un motor de contenedores: cada pull request ejecuta allí el recorrido completo (Ubuntu 24.04). En Linux x86-64 se ejecutan las comprobaciones de ordenador; compilar para una consola necesita allí emulación y no se ha probado | Una imagen hecha con `mdk pack`, arrancada en una consola |
| MUN OS seguido | **Disponible**: v0.1.0-dev.6, una revisión de desarrollo de la rama `dev` de MUN OS, aún sin etiqueta de versión (`mun-os.lock.json`). Se puede comprobar contra una revisión sin publicar con el mismo rigor, en un ordenador ([abajo](#otra-revisión-de-mun-os)) | — |
| Cliente estático en C (`client/c`): datos de la sesión, restauración y guardado confirmado | **Disponible**: probado contra el simulador y contra partidas guardadas tal como las escribe una consola | Guardados escritos en una consola |
| Simulador de sesión | **Disponible**: la disposición de la sesión, el servicio de guardado y sus códigos, cómo termina una sesión (con todos los procesos del juego, en Linux), los pasos del arranque que da él mismo y las notas que una consola daría de los guardados, algunos con los nombres que les da MUN OS después de v0.1.0-dev.5 ([más](#el-simulador)) | Lo que no reproduce: el sandbox, los dispositivos, el almacenamiento de una consola, la primera imagen en pantalla |
| Guardados por directorio (`[saves]`) | **Disponible**: se comprueban con la regla de MUN OS, se escriben en el manifiesto del juego y se simulan con una captura al final de la sesión ([más](#guardados-por-directorio-en-el-simulador)) | Las capturas que una consola hace durante la partida; un corte de corriente o un almacenamiento retirado |
| Un paquete MUN Shape (`card.shape`) | **Disponible**: lo juzga el comprobador con el que lo lee una consola; la copia que se comprobó es la que va en la tarjeta ([más](#la-tarjeta)) | Cómo lo dibuja una consola |
| El menú propio de un juego (`[menu.ID]`, `MUN_MENU_ENTRY`), desde MUN OS v0.1.0-dev.6 | **Disponible**: lo juzga la regla de MUN OS, lo escribe su herramienta de tarjetas en el manifiesto del juego en el orden declarado, se lee de vuelta en la imagen y se simula con la variable puesta para una opción y ausente para Jugar ([más](#la-tarjeta)). Con v0.1.0-dev.5, que no tiene menú, se rechaza un proyecto que lo declara (`E-MENU`) | La fila de opciones en una consola, y una opción elegida allí |
| La pantalla frontal (`[front_display]`, `MUN_DISPLAY_SOCKET`), desde MUN OS v0.1.0-dev.6 | **Experimental**, como lo es en MUN OS: un proyecto la declara, `mdk check` juzga la declaración con la regla de MUN OS y `mdk pack` la lleva al paquete ([más](docs/front-display.es.md)). `mdk sim` da al juego un panel simulado, escribe sus imágenes y lo ejecuta con el panel ausente, ocupado, perdido o en reposo (en Linux; `--container` en macOS). Un cliente en C, `client/c/mun_display.h`, `Mun.front_display()` en el adaptador de Godot 4, y cuatro ejemplos, `samples/panel-ramp`, `samples/panel-sonar`, `samples/panel-lock` y `samples/panel-terminal`. Aún no hay adaptador de Godot 3 | Un panel |
| Ejemplo `samples/hello-mun` (C; SDL2, OpenGL, OpenAL; perfil `linux-arm64-gl-v0`) | **Disponible**: compila, pasa las comprobaciones, se empaqueta y se ejecuta en el simulador, dibujando con el renderizador por software de Mesa | Una pantalla, el sonido, un mando |
| Godot 3 (`engines/godot3`): un adaptador en GDScript, la compilación del motor para MUN y un ejemplo | **Disponible**, con una sola versión del motor, la que nombra `engines/godot3/engine.pin`: FRT, compilado desde sus fuentes fijadas por `engines/godot3/template/build.sh` con un flujo para sockets UNIX, el paquete del juego tomado del contenido de la tarjeta y el endurecimiento del devkit. El ejemplo se compila, pasa `mdk check`, se empaqueta, guarda y restaura, dibuja por software y termina limpiamente al recibir SIGTERM, todo en el simulador ([más](engines/godot3/README.md)) | Una pantalla, el sonido, un mando, el almacenamiento de una consola |
| Godot 4.7.2 (`engines/godot`): un adaptador en GDScript, la compilación del motor para MUN y un ejemplo | **Beta**: una sola versión exacta, 4.7.2-stable, que `engines/godot/fetch.sh` descarga y verifica y `engines/godot/template/build.sh` compila con el paquete del juego tomado del contenido de la tarjeta, SIGTERM como la salida propia del motor, todo final acotado (2,5 s; después, estado 70) y el endurecimiento del devkit. El ejemplo se compila, guarda, restaura y termina limpiamente en el simulador. Un juego de Godot 4 necesita un servidor de pantalla, que solo da el perfil beta de abajo: no se hace imagen del juego para él ([más](engines/godot/README.md)) | Todo: todavía sin imagen |
| Servidor de pantalla y Vulkan 1.3 (perfil `linux-arm64-wayland-v0`, desactivado salvo que un proyecto lo nombre) | **Beta**: MUN OS aún no tiene este perfil, en el que un juego dibuja a través de un servidor de pantalla y puede usar Vulkan 1.3; el devkit tiene su propia lectura temprana de él. Un proyecto que lo nombra puede compilarse y comprobarse contra esa lectura, y `mdk sim --container` da a su sesión un servidor de pantalla propio (Weston, sin pantalla detrás) y un dispositivo Vulkan por software: `samples/hello-vulkan` y el ejemplo de Godot 4 dibujan ahí, y la captura del propio servidor lo muestra. `mdk pack` lo rechaza (`E-PROFILE-BETA`). OpenGL y los perfiles que tiene un MUN OS publicado no cambian | La GPU de una consola, su controlador y su velocidad: de esto no se sabe nada de ellos |
| Otros motores | Nada todavía | |

Qué cambió, y cuándo, está en el [registro de cambios](CHANGELOG.md). Con
qué MUN OS funciona el devkit, y qué establece cada uno de sus pasos, está
en [compatibilidad con MUN OS](docs/compatibility.es.md).

Los perfiles de ejecución son de MUN OS y allí son provisionales: sus
documentos dicen que solo se han medido en máquinas virtuales.

## Qué necesitas

- Python 3.9 o posterior.
- Las herramientas del propio MUN OS, en la revisión que nombra
  `mun-os.lock.json`. `mdk os fetch` clona exactamente esa revisión en
  `.local/mun-os`; `--mun-os` o `MUN_OS_DIR` nombran otra copia, y
  `../mun-os`, junto al devkit, se usa cuando no hay otra. `mdk` dice qué
  revisión encuentra y avisa cuando difiere de la fijada.
- e2fsprogs 1.47 o posterior, para hacer la imagen del juego (macOS:
  `brew install e2fsprogs`).
- Git, con el que `mdk os fetch` clona MUN OS.
- Un motor de contenedores que ejecute `linux/arm64` (`docker`), para
  compilar para una consola. En un ordenador ARM64 la compilación es
  nativa.

`./mdk doctor` comprueba Python, las herramientas de MUN OS, e2fsprogs y el
motor de contenedores, y dice qué hacer con lo que falte.

### Interfaz no oficial

¿Prefieres botones a la terminal? Descarga
[v0.3.0](https://github.com/jeeve-javari/mun-devkit-GUI/releases/tag/v0.3.0)
o clona este repositorio, y abre la ventana de este fork:

```sh
./mdk-gui
# o
./mdk gui
```

Setup, proyecto nuevo, compilar, comprobar, empaquetar, simular y **Play in
MUN OS** están en [docs/gui.md](docs/gui.md). En Windows el camino admitido
es WSL 2 + Docker; jugar en la consola virtual también necesita QEMU y una
imagen de MUN OS (`mun get`). Las preguntas del SDK oficial siguen en
[Play-MUN/mun-devkit](https://github.com/Play-MUN/mun-devkit).

## De nada a una partida guardada

¿Es tu primera vez con MUN? [Tu primer juego para MUN](docs/first-game.es.md)
es una sola página, de una carpeta vacía a un juego que guarda y recupera,
en C, con Godot 3 o con Godot 4. En breve, para un juego en C:

```sh
./mdk doctor                    # qué tiene este ordenador y qué le falta
./mdk os fetch                  # una vez: las herramientas de MUN OS en la revisión fijada
./mdk env build                 # una vez: el entorno de compilación (necesita la red)

./mdk new star-well --title "Star Well" --id org.example.star-well
cd star-well
../mdk build                    # compilar dentro del entorno
../mdk check                    # la compilación contra su perfil de ejecución
../mdk pack                     # build/star-well.mun (o .img), y un registro de lo que contiene
../mdk sim --container --fresh --env MUN_HELLO_HEADLESS=1 \
           --env "MUN_HELLO_SCRIPT=up up up save wait quit"     # una sesión que guarda
../mdk sim --container --env MUN_HELLO_HEADLESS=1 \
           --env "MUN_HELLO_SCRIPT=up save wait quit"           # la siguiente restaura
```

`mdk pack` hace lo que lee el MUN OS en uso. Con uno cuya herramienta de
tarjetas escribe paquetes de juego, es `build/NAME.mun`, el archivo que una
consola toma de su biblioteca (`docs/library.md` de MUN OS); su nombre debe
seguir la regla de la consola, que `mdk check` y `mdk pack` preguntan a esa
herramienta antes de escribir nada (`E-PACKAGE-NAME`). Con v0.1.0-dev.5 es la imagen de
disco `build/NAME.img`. Una herramienta que continúa a partir de un
empaquetado (un script de publicación) ejecuta `mdk pack --json` y lee el
único objeto JSON de la salida estándar, nunca las frases: `made`, con el
nombre, el tamaño y el SHA-256 del paquete y los de su registro, o `failed`,
con el error. Solo toma un paquete con estado 0 y un `made` completo. La
respuesta llega cuando el paquete ya está en su sitio: si no puede
escribirse (`E-PACK-RESULT`), el paquete se queda y la herramienta vuelve a
empaquetar. El registro, `build/NAME.card.json`, nombra el
archivo que describe, su SHA-256 y, cuando el MUN OS en uso la da, la
edición del juego ([más abajo](#la-tarjeta)). Un proyecto empaquetado con
una revisión y después con la otra conserva una sola imagen: cuando la
nueva está en su sitio, se borra el archivo anterior del otro tipo si,
al borrarlo, sigue siendo el archivo que nombra el último registro, con sus
bytes. Uno que haya cambiado, se haya sustituido o se haya convertido en un
enlace entretanto se queda con su nombre; si ese nombre vuelve a estar
ocupado, se conserva en `build/.mdk-previous-*/` y `W-CARD-CLEANUP` dice
dónde. Un archivo que siga abierto para escritura en otro sitio (una imagen
conectada a una consola virtual, por ejemplo) puede cambiar sin que se vea:
desconéctalo antes de volver a empaquetar.

`mdk new` copia el ejemplo nativo con el nombre del proyecto (`--engine
godot3` o `--engine godot4` copian el ejemplo de ese motor); desde
entonces el proyecto es suyo. `tests/test_journey.py` ejecuta exactamente
estos pasos y exige cada resultado. `make sample`, en la raíz, compila y
empaqueta el propio ejemplo; `make check` ejecuta las pruebas que este
ordenador puede ejecutar y nombra las que omitió, y `make check-full` falla
con cualquiera que no pueda ejecutar.

`make dev-tools` instala los cuatro analizadores de Python (bandit, mypy,
pyflakes y ruff) con versiones y hashes fijados (`tools/dev-requirements.txt`) en
`.local/venv`, y `make analyse` los ejecuta. Un aviso se corrige o, cuando no es un defecto,
se marca en su propia línea con la regla y el motivo
(`# nosec B603: ...`); nunca para un fichero o una regla enteros. mypy
comprueba `mdk` para Python 3.9 (`mypy.ini`) y no debe encontrar nada. El código
C se compila con el analizador del compilador en el entorno de compilación
y no da ningún aviso.

Para probar el juego en la consola virtual de MUN OS, arranca una como
dice su `docs/getting-started.md`, desde su copia (`.local/mun-os` después
de `mdk os fetch`), copia la imagen a su `.local/gamecards/NAME.img` (un
`NAME.mun` es la misma imagen) e introdúcela con `./mun dev vm play
card-attach NAME`, o arranca con `./mun play --card NAME`. Jugado así es
una tarjeta entera, y su partida se guarda en esa tarjeta, con cualquiera
de las dos revisiones. En una consola con la biblioteca activada
(experimental en v0.1.0-dev.6; `docs/library.md` de MUN OS), copia
`NAME.mun` en una carpeta llamada `MUN` en la raíz de una microSD exFAT y
abre **Games**: la partida se guarda en la consola, por la edición del
paquete, así que un paquete cuyo juego ha cambiado es una edición nueva y
empieza sin partidas.

### Otra revisión de MUN OS

`mun-os.lock.json` es la revisión de MUN OS con la que se comprobó este
devkit. `mdk` distingue dos cosas del MUN OS que encuentra: si las
herramientas que lee de él son las fijadas, y si es exactamente ese commit.
Otras herramientas son un aviso; las mismas herramientas en otro commit se
dicen sin aviso. Con `MDK_STRICT_PIN=1` solo pasa ese commit exacto. Para trabajar contra un MUN OS que todavía no se ha
publicado, registra esa revisión exacta en tu ordenador y pídela por su
nombre:

```sh
mdk os reference --mun-os ../mun-os      # su commit, el árbol de herramientas y las sumas, guardados en .local/
MDK_OS_REFERENCE=development mdk check   # comprobado contra esa revisión, con el mismo rigor que contra el pin
```

Nada de ello se escribe en el devkit, y sin la variable se usa el pin
publicado, como siempre.

### El entorno de compilación

`mdk build` ejecuta la orden de compilación del proyecto en un contenedor
Debian 13 ARM64 cuyos paquetes vienen de la misma instantánea fechada de
Debian que la imagen de MUN OS (`tools/env/Dockerfile`), sin acceso a la
red. El programa se enlaza así contra las versiones de las bibliotecas que
tiene una consola de esa línea de MUN OS, y la compilación no depende de lo
que tenga instalado el ordenador. `mdk env info` imprime las versiones del
compilador y de las bibliotecas.

### Las comprobaciones

`mdk check` lee el ejecutable de entrada y el contenido antes de hacer una
tarjeta:

```
E-ARCH    game is a 64-bit little-endian x86-64 program. MUN runs 64-bit AArch64 Linux programs.
          Build or export it for Linux ARM64 (aarch64); a Windows, macOS or x86-64 build must be made again.

E-LIB     game needs libcurl.so.4, which the profile linux-arm64-gl-v0 does not provide.
          The profile provides: libEGL.so.1, libGL.so.1, libSDL2-2.0.so.0, ...
          Link it into the game statically, or drop the feature that uses it. The card's content is
          read-only data: a library placed there cannot be loaded.
```

Cada hallazgo tiene un código estable, qué está mal y qué hacer. Todos los
códigos que puede decir `mdk`, en cada una de sus órdenes, están en
[docs/errors.md](docs/errors.md). La tarjeta en sí la valida la herramienta
de MUN OS, cuyos códigos están en `docs/game-cards.md` de MUN OS.

Termina con lo que una consola permite al perfil del juego y lo que el
proyecto ocupa de ello. [Los límites que un juego encuentra en una
consola](docs/limits.es.md) los lista todos: los que se comprueban antes
de una consola y los que solo aplica una consola.

### Endurecimiento

El ejemplo, un proyecto iniciado a partir de él y el cliente se compilan
con las opciones de `mk/hardening.mk`: `-fstack-protector-strong`,
`-fstack-clash-protection`, `-D_FORTIFY_SOURCE=3` (en una compilación que
optimiza), `-mbranch-protection=standard`, `-fPIE -pie` y
`-Wl,-z,relro -Wl,-z,now -Wl,-z,noexecstack`. Cada una se prueba antes en
el compilador y se deja fuera si la rechaza, de modo que el mismo makefile
compila en otro sistema.

Después `mdk check` lee el resultado, no el makefile:

```
hardening position-independent executable: yes; full RELRO: yes; non-executable stack: yes;
          stack protector: yes; fortified calls: yes; branch protection: yes
```

Seis propiedades están en el propio programa. La protección contra el
choque de pila no deja marca en él, y un programa solo muestra que *alguna*
función tiene canario: para eso, `mdk build` guarda las órdenes del
compilador que imprimió la compilación (`build/compile-commands.json`) y
`mdk check` exige todas las opciones en cada una de ellas.

`build.hardening`, en `mun-project.toml`, dice en qué caso está un
proyecto:

| Valor | Para | Una propiedad u opción que falta |
| --- | --- | --- |
| `"required"` | Un programa que compilas tú. El ejemplo y `mdk new` dicen esto | Un error: `E-HARDEN`, `E-HARDEN-BUILD` |
| `"report"` (por defecto) | Un ejecutable que no compilaste tú: la plantilla de exportación de un motor, un programa enlazado con una biblioteca compilada en otra parte | Un aviso, `W-HARDEN`. La comprobación pasa |

El segundo caso existe por la protección de saltos: el enlazador marca un
programa para BTI y PAC solo cuando todos sus objetos están marcados, y los
objetos de un motor o de una biblioteca no son del desarrollador para
recompilarlos.

### La tarjeta

`mdk pack` ejecuta `mun-card create` de MUN OS y después
`mun-card inspect`, y escribe `build/<name>.card.json`: el SHA-256 de la
imagen, lo que una consola lee de ella, el hash y las bibliotecas del
ejecutable, y las revisiones de las herramientas; y la edición de la
tarjeta, el nombre que MUN OS da al contenido del juego esté donde esté,
cuando el MUN OS en uso la indica (las versiones hasta v0.1.0-dev.5 no lo
hacen). Las mismas entradas y el
mismo e2fsprogs dan la misma imagen, byte a byte.

Los dos se hacen en una carpeta propia del empaquetado dentro de `build/` y
se colocan en su sitio solo cuando la tarjeta se relee tal como se
comprobó: un empaquetado rechazado o fallido deja la última imagen y su
registro como estaban. Primero va la imagen y después su registro; si el
registro no puede seguirla, se restituye la imagen anterior
(`E-CARD-WRITE`). Si la ruta de la imagen la ocupa algo que no es un archivo,
como una carpeta o un enlace, se rechaza antes de mover nada y se deja como
está (`E-CARD-WRITE`). Dos movimientos no son uno: un ordenador que se detiene
entre ambos puede dejar la imagen nueva junto al registro anterior, que
nombra otro `image_sha256`, y no se contemplan dos empaquetados del mismo
proyecto a la vez.

Si `mdk pack` no puede borrar la imagen anterior después de colocar la
imagen nueva y su registro, el empaquetado termina con éxito. El aviso
`W-CARD-CLEANUP` indica dónde encontrar la imagen anterior.

Un juego que escribe sus propios archivos de guardado, y no guarda a través
de la sesión, dice cuáles son en `mun-project.toml`, con las cuatro claves
del manifiesto de la tarjeta y su mismo significado (`docs/saves.md` de
MUN OS, «Directory saves»):

```toml
[saves]
directory = ".mygame/save"     # under the game's home
units = ["*.sav"]              # which files there are saves
checks = ["zlib"]              # how the console knows each is whole
max_bytes = 1048576
```

`mdk check` juzga la declaración con la regla del propio MUN OS
(`E-SAVES`), `mdk pack` la pone en la tarjeta y el registro repite lo que
una consola lee en ella, y `mdk sim` ejecuta la sesión que una consola da a
un juego así ([más abajo](#guardados-por-directorio-en-el-simulador)). Un
juego hecho con la biblioteca cliente o con el adaptador de un motor no
declara nada de esto.

Un juego puede ofrecer opciones además de Jugar en su pantalla previa: su
propio menú (`docs/game-cards.md` de MUN OS, en inglés, "The game's menu").
Cada opción es una tabla en `mun-project.toml`, con el ID con el que se
arranca el juego y las claves del propio manifiesto:

```toml
[menu.gallery]
label = "Gallery"
icon = "gallery"               # optional: achievements, gallery or settings

[menu.extras]
label = "Extras: más niveles"  # a colon, accents: shown as written
```

La fila muestra Jugar y después las opciones en el orden en que están
escritas. `mdk check` las juzga con la regla del propio MUN OS (`E-MENU`:
hasta cuatro, un nombre de 1 a 24 caracteres, ni `play` ni `eject` como
ID); una clave de una opción que no sea `label` ni `icon` se rechaza
(`E-PROJECT`), para que una mal escrita nunca se pierda sin aviso.
`mdk pack` entrega las opciones a la herramienta de tarjetas en ese orden y
las lee de vuelta en la imagen, y el registro las repite (`card.menu`).
Forman parte del manifiesto, y por tanto de la edición del juego: añadir,
quitar, reordenar o renombrar una da otra edición. Un proyecto que no
declara menú da el mismo paquete que antes. El MUN OS en uso debe tener el
menú: con v0.1.0-dev.5, que no lo tiene, un proyecto que lo declara se
rechaza (`E-MENU`) en vez de empaquetarse sin sus opciones. La consola
arranca el juego desde una opción con su ID en `MUN_MENU_ENTRY`, y desde
Jugar sin esa variable; lo leen `mun_get(session, MUN_FACT_MENU_ENTRY)` en
C y `Mun.menu_entry` en los adaptadores de Godot.

Una tarjeta también puede vestir la consola con la identidad del juego
mientras está puesta: un paquete MUN Shape, datos que MUN OS dibuja con su
propio código (su `docs/shape.md`). La carpeta del paquete se nombra en
`[card]`:

```toml
shape = "shape"                # the folder that holds shape.json
```

`mun-card shape init <folder>`, de MUN OS, escribe una plantilla, o una
copia de uno de sus ejemplos, para empezar. `mdk check` juzga el paquete
con el comprobador con que lo lee una consola, y dice si una consola usaría
todo, parte o nada de él; solo un paquete usado entero va a la tarjeta
(`E-SHAPE`). Con `shape_partial = true` la tarjeta se hace con lo que se
usa, y la comprobación enumera lo que se descarta (`W-SHAPE-PARTIAL`).
`mdk pack` juzga y empaqueta una copia del paquete, hecha con la
preparación del propio MUN OS (los archivos que toma una tarjeta y ninguno
más), así que una edición de la carpeta mientras se ejecuta llega al
siguiente empaquetado y no a este. La herramienta de tarjetas de MUN OS
pone esa copia en el contenido como `mun-shape/`, un nombre que el propio
contenido no puede tener; después el paquete de la tarjeta se compara con
la copia, archivo por archivo y byte a byte (`E-SHAPE`), y el registro
repite lo que una consola lee de la imagen (`shape`).

### El simulador

`mdk sim` ejecuta el juego como una sesión: una copia del ejecutable
arrancada sin argumentos, `work/` como su directorio personal, los datos
`MUN_*`, la partida restaurada desde un directorio de tarjeta
(`build/sim-card`), y un socket de guardado que responde como el de la
consola, con sus códigos y sus frases.

```sh
mdk sim --container --fail no_space      # todo guardado se rechaza como tarjeta llena
mdk sim --container --fail save_failed:1 # el siguiente guardado no se atiende; el de después sí
mdk sim --container --fail closed:1      # la consola cierra sin responder la conexión del siguiente guardado
mdk sim --container --stop-after 5       # SIGTERM a los 5 s, SIGKILL 3 s después
mdk sim --container --save-delay 2       # una tarjeta lenta
mdk sim --container --hold-saves --stop-when saving   # detenido con un guardado sin responder
mdk sim --container --stop-when saved    # detenido cuando la tarjeta ya tiene una partida
mdk sim --container --stop-when ready    # detenido cuando el juego ha creado el archivo que nombra su MUN_SIM_READY_FILE
mdk sim --container --libraries          # lo que el juego carga al ejecutarse, y qué parte no promete el perfil
mdk sim --container --screenshot build/screen.png --stop-when ready   # un perfil con servidor de pantalla: su propia imagen de la pantalla
mdk sim --container --fresh              # empezar sin partida
mdk sim --container --menu-entry gallery # arrancado desde esa opción del menú del juego: MUN_MENU_ENTRY=gallery
```

Sin `--fresh`, la tarjeta simulada conserva su partida de una sesión a la
siguiente: esa es la orden de cada día, y `--fresh` la manera de empezar de
nuevo. En un ordenador sin tarjeta de sonido (el entorno de compilación lo
es) la sesión recibe un dispositivo de sonido silencioso, y el resumen lo
dice.

Sin `--menu-entry` una sesión arranca como lo hace Jugar, sin
`MUN_MENU_ENTRY` en absoluto. Un ID que el menú del proyecto no declara se
rechaza como lo rechaza el lanzador de una consola (`E-SIM-MENU`,
`entry_unknown`), antes de tocar nada, y también `--env MUN_MENU_ENTRY=...`:
esa variable la pone la consola, como todas las de la sesión (`HOME`,
`MUN_CARD_ID`, `MUN_SAVE_SOCKET` y las demás que lista MUN OS;
`E-SIM-ENV`). `--env` es para las del propio juego. El registro dice desde qué opción arrancó
la sesión (`menu_entry`, null para Jugar); el registro de lanzamiento de
una consola no lo lleva.

Sin `--language` una sesión no le dice al juego ningún idioma, como no lo
dice la revisión de MUN OS a la que está fijado el devkit. Con
`--language CODE` se lo dice como lo hace un MUN OS que tiene idiomas:
`MUN_LANGUAGE=CODE`, con `LANG` y `LANGUAGE` para el motor. `CODE` es uno
de los idiomas del MUN OS en uso; uno que no dice idioma a los juegos
rechaza la opción (`E-SIM-LANGUAGE`), y `--env` no pone ninguna de las
tres. El registro dice el idioma indicado (`language`, null si ninguno).
Los adaptadores de Godot lo dan como `Mun.language`.

Cuando termina el propio proceso del juego, lo que dejó en marcha se
termina como lo hace una consola (SIGTERM y, 3 s después, SIGKILL), y solo
entonces acaba la ejecución: un proceso auxiliar que el juego arrancó no
puede seguir escribiendo cuando `mdk sim` ya ha terminado. Un guardado que
se pide cuando el juego ya se ha detenido se rechaza (`no_session`), y uno
que la tarjeta ya había aceptado se escribe: cada uno se decide una sola
vez frente al final de la sesión, y cuenta una vez. Los `saves` del
registro se leen cuando el servicio de guardado se ha detenido
(`save_service`); si no se vio detenerse en 2 s, la cuenta puede quedarse
corta, la ejecución lo dice (`E-SIM-SAVE-SERVICE`) y su estado es 4. El
registro dice cuántos
procesos quedaban (`ended`); si no pudo verse que terminaran todos, la
ejecución lo dice (`E-SIM-PROCESSES`) y su estado es 4. El servidor de
pantalla de la sesión no es del juego, y no se toca. Esto requiere Linux,
que `--container` da en cualquier ordenador; en otro sistema, sin
contenedor, una sesión sigue solo al propio proceso del juego. Si Linux no
lo permite (la tabla de procesos no se puede leer, o el simulador no puede
quedarse con lo que el juego deja en marcha), la sesión se rechaza antes de
tocar nada, y la partida se conserva incluso con `--fresh`
(`E-SIM-PROCESSES`).

El registro separa lo que vio el simulador de lo que dijo el juego.
`stages` son los pasos que da el propio simulador, en segundos desde el
inicio de la sesión, con los nombres que da a esos mismos pasos el
registro de lanzamientos de una consola (`docs/runtime.md` de MUN OS):
`staged` (el ejecutable copiado), `running` (el juego arrancado) y `result`
(terminó). `ready` es cuándo vio el simulador la palabra del propio juego,
el archivo que nombra `MUN_SIM_READY_FILE` (lo busca cada 20 ms mientras el
juego se ejecuta), o `null`: lo que dice el juego, no una señal de que
hubiera algo en pantalla. Nunca se anota una primera imagen:
`first_image.seen` es falso, y `first_image.why` dice por qué para el
perfil. Después de v0.1.0-dev.5, el lanzador de MUN OS distingue la
primera imagen de un juego donde puede, por el búfer que muestra la tarjeta
gráfica, y termina un juego que no muestra ninguna (`no_image`); el
simulador no tiene de dónde distinguirla, y una `--screenshot` es lo que
tenía el servidor de pantalla cuando el juego dijo que estaba listo.
`notes` son los códigos con que la consola diría qué fue de los guardados
(`docs/saves.md` de MUN OS, "What the player is told"), decididos por el
último guardado que pidió el juego, en el orden en que lo pidió: `saved`,
`not_saved`, `save_unconfirmed`, `saved_earlier`, `no_save_asked`,
`restored_previous` y `save_other_generation`, y para los guardados por
directorio los de su captura. Como en una consola, una petición respondida
con `save_busy`, o con `no_session` cuando la sesión ya terminó, está en
`saves` y no decide ninguna nota, y una que aún se comprueba no es una
escritura enviada. Lo que el simulador no hace no tiene etapa
ni nota: las comprobaciones del lanzador antes de que se detenga el panel
(`no_display`, `too_hot`), el shell detenido y restaurado, una tarjeta
retirada o un lector perdido (`lost_after`, `not_delivered`), un lanzador
reiniciado (`not_watched`, `unchecked`, `not_finished`) y el botón del
sistema.

No reproduce el sandbox (usuario, dispositivos, sistema de solo lectura,
contenido no ejecutable, límites de memoria y de tareas), la pantalla, el
sonido o los dispositivos de entrada, ni una tarjeta real. Un juego que
pasa en él sigue los contratos; si se ejecuta en una consola se establece
en una consola.

#### Guardados por directorio en el simulador

Un proyecto que declara `[saves]` recibe del mismo `mdk sim` la sesión que
una consola da a un juego así, sin tener que pedir nada más:

- ni archivo de partida ni socket de guardado (`MUN_SAVE_FILE` y
  `MUN_SAVE_SOCKET` no se definen);
- antes de que el juego arranque, la partida de la tarjeta se comprueba
  entera con las reglas del propio MUN OS (formato, juego, nombres de
  archivo, tamaños, hashes y la comprobación de cada unidad) y sus
  unidades se escriben en `directory`; una partida que no las pasa se
  rechaza entera, y en su lugar se devuelve la copia anterior cuando esta
  sí las pasa;
- cuando han terminado todos los procesos del juego, también los que dejó
  en marcha, que se terminan como lo hace una consola (SIGTERM y, 3 s
  después, SIGKILL), el directorio se copia una vez a la tarjeta. Una
  unidad que falta o está incompleta conserva su última versión guardada,
  una nueva que está incompleta se deja fuera, los archivos que no
  coinciden con ningún patrón, los enlaces y los archivos con un segundo
  nombre no se guardan, no se escribe nada cuando nada ha cambiado y nunca
  se hace una partida vacía. Cada una de estas cosas se dice. Un directorio
  que el juego apartó o sustituyó, él mismo o a través de una carpeta que
  lo contiene, no es el que la sesión vigilaba: no se copia nada de él, y
  la tarjeta conserva lo que tenía.

El resultado del juego es suyo y el estado lo dice como para cualquier
juego; lo que fue de sus archivos se dice aparte. Una captura que no pudo
hacerse o escribirse (`E-SIM-NOT-SAVED`) deja la tarjeta como estaba. Una
partida que llegó a ponerse en su sitio en la tarjeta y después no pudo
confirmarse (su carpeta no pudo sincronizarse, o no se pudo leer de vuelta)
se da en cambio por dudosa: el registro lleva `capture.state`
`unconfirmed` y la nota `save_unconfirmed`, la tarjeta puede tenerla, y la
siguiente sesión muestra cuál tiene. En ambos casos el estado es 4 cuando
el propio juego terminó bien, y 3 cuando no.

```sh
mdk sim --container                      # jugar; los archivos se devuelven la próxima vez
mdk sim --container --fresh              # empezar desde una tarjeta sin partida
mdk sim --container --stop-when ready    # terminarla como una consola, y después copiar
```

Lo que muestra y lo que no: una consola también copia las unidades durante
la sesión, en cada momento que puede demostrar que es un punto de
guardado. Eso no se simula: una ejecución no dice nada de un corte de
corriente, de una tarjeta retirada ni de un punto de guardado en mitad de
la partida, y el simulador lo dice antes de que el juego arranque y en el
registro (`directory_saves.limits`). Saber que han terminado todos los
procesos del juego requiere Linux, así que en otro ordenador se ejecuta con
`--container` (sin él, `E-SIM-SAVES`). Lo que pertenece al servicio de
guardado de un juego que guarda a través de la sesión (`--stop-when saving`
o `saved`, `--fail`, `--save-delay`, `--hold-saves`, y `--env` para
`MUN_SAVE_FILE`, `MUN_SAVE_SOCKET` o `HOME`) se rechaza para un juego así
antes de tocar nada.

## Guardar desde C

```c
#include "mun.h"

mun_session *session;
mun_open(&session);

static char payload[MUN_SAVE_LOAD_MAX_BYTES];
size_t length;
mun_save_info info;
switch (mun_save_load(session, payload, sizeof payload, &length, &info)) {
case MUN_OK:      /* parse `payload`, a JSON object, by info.schema */ break;
case MUN_NO_SAVE: /* a new game */ break;
default:          /* unavailable or damaged: start without it */ break;
}

mun_save_result result;
if (mun_save_write(session, 1, "{\"level\":3}", 11, 25000, &result) == MUN_OK)
    show_saved();                       /* only now: the card holds it */
else
    show_not_saved(result.code);        /* "no_space", "card_removed", ... */
```

Qué significa un rechazo para el juego:

| `result.code` | Qué pasó | Qué hacer |
| --- | --- | --- |
| `no_space`, `card_removed`, `card_mismatch`, `card_unavailable`, `save_path_unsafe`, `write_failed`, `sync_failed`, `reader_unavailable` | La tarjeta, o el lector, no pudo aceptar la partida. La que tenía antes está intacta | Decírselo al jugador; el siguiente intento necesita que cambie la situación de la tarjeta |
| `save_failed`, `save_busy` | La consola no pudo atender esta petición (estaba ocupada con otro guardado, o no pudo pasar este). No se escribió nada | Pasajero: decir «no guardado» y ofrecer el guardado de nuevo en el siguiente punto de guardado del juego. No reintentar en bucle |
| `save_too_large`, `save_invalid` | La propia petición | Un fallo del juego: corregir los datos |

Dos cosas que un juego no ve como respuesta a un guardado, en MUN OS
posterior a v0.1.0-dev.5:

- Una sesión que no se pudo preparar termina antes de que el juego
  arranque, con el resultado de lanzamiento `prepare_failed`. El jugador
  vuelve al menú de la consola; no se ejecuta código del juego, así que no
  hay nada que tratar, y el simulador no lo produce.
- El servicio de tarjetas de la consola funciona dentro de un límite de
  memoria. La partida más grande que cabe en una tarjeta cabe de sobra en
  él. Si el servicio terminara mientras escribe, la tarjeta conserva su
  última partida completa, y al juego se le dice que el guardado no se hizo
  (un rechazo, o una conexión cerrada: `MUN_IO`).

Una conexión que la consola cierra sin responder es `MUN_IO`, y la falta de
respuesta a tiempo es `MUN_TIMEOUT`: las dos terminan la llamada, nunca una
espera sin fin, y las dos dejan el resultado sin conocer hasta que el
siguiente arranque lea la partida.

`mun_save_write` bloquea hasta que la consola responde: llámala fuera del
hilo que dibuja. `client/c/mun.h` documenta cada función, estado y regla.
Compila `mun.c` dentro del juego; no hay biblioteca compartida.

La pantalla frontal tiene su propio cliente al lado, `mun_display.h` y
`mun_display.c`, experimental como el panel
([docs/front-display.es.md](docs/front-display.es.md)).

## Organización

```
mdk                    the host tool's entry point
tools/mdk/             its source (Python, standard library only)
tools/env/             the build environment's definition
client/c/              mun.h, mun.c and the client's test program
mk/hardening.mk        the options a console program is compiled with
contracts/profiles/    what mdk checks a build against, per runtime profile
samples/hello-mun/     the native sample
samples/hello-mun-godot/   the same small game as a Godot project
samples/hello-vulkan/      the smallest program that draws with Vulkan 1.3, with no engine (beta)
samples/panel-ramp/        the first picture on the front display: sixteen greys and a count (experimental)
samples/panel-sonar/       a small scene for the front display that plays the same without it (experimental)
samples/panel-lock/        a lock to pick on the front display with the pad (experimental)
samples/panel-terminal/    a locked word terminal on the front display (experimental)
engines/godot/         the Godot adapter, and how to fetch the pinned engine
samples/hello-mun-godot3/  the same small game as a Godot 3 project
engines/godot3/        the Godot 3 adapter, and the build of the engine for MUN
tests/                 host tests; the sample's run in the environment
mun-os.lock.json       the MUN OS revision the devkit was checked against
LICENSE, LICENSES/     the licence texts; docs/licensing.md says which covers what
```

## Contribuir

Las correcciones, las pruebas, los ejemplos, las traducciones y los
informes de lo que pasó en tu ordenador son bienvenidos:
[contribuir](CONTRIBUTING.es.md) dice cómo viaja un cambio y con qué debe
llegar, y quien participa sigue el
[código de conducta](CODE_OF_CONDUCT.es.md). Las preguntas van en un issue
o en el canal de desarrolladores del [Discord de MUN](https://discord.gg/UxgExjjhxH); las decisiones
quedan en los issues. Un problema de seguridad va en privado al mantenedor
([seguridad](SECURITY.es.md)).

## Licencia

Tres licencias, según dónde acaba cada parte
([licencias](docs/licensing.md)):

- las herramientas, bajo la [Apache License 2.0](LICENSE);
- el cliente que un juego compila dentro de sí (`client/c`), bajo la Apache
  License 2.0 con las excepciones de LLVM, para que un juego lo distribuya
  sin tener que incluir nada;
- los ejemplos, los complementos para motores y lo que copia `mdk new`,
  bajo [MIT No Attribution](LICENSES/MIT-0.txt): tuyos para usarlos como
  quieras.

El devkit es libre para hacer, probar y distribuir juegos. Publicar un
juego como lanzamiento oficial de MUN es un servicio aparte, con su propio
acuerdo, y los
nombres y logotipos de MUN y Play MUN no se licencian
([NAME-AND-LOGO.txt](NAME-AND-LOGO.txt)).
[docs/third-party.md](docs/third-party.md) enumera lo que usa el devkit.

Esta página es una traducción; si difiere de la [inglesa](README.md), vale
la inglesa.
