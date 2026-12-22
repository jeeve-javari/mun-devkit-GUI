# Los límites que un juego encuentra en una consola

[English](limits.md) · **Español**

Lo que MUN OS limita a un juego, y dónde te avisa el devkit de cada límite
antes de que lo haga una consola. Todas las cifras las fija MUN OS, y su
[página de ejecución](https://github.com/Play-MUN/mun-os/blob/dev/docs/runtime.md)
(«Bounds and their reasons») es la referencia: da la razón de cada límite
y dónde se fija. El devkit guarda en `contracts/profiles/` las cifras que
necesita una comprobación, y sus pruebas las comparan con el MUN OS contra
el que se prueba.

`mdk check` termina con lo que la consola permite al perfil del juego y lo
que el proyecto ocupa de ello:

```
limits   entry 0.07 of 64 MiB; launch store 128 MiB: 127.93 MiB left once the entry is copied
         memory 2 GiB, tasks 64, /dev/shm 512 MiB: provisional in MUN OS, not applied by mdk sim
```

## Lo que se comprueba antes de una consola

| Límite | Cifra | Quién lo dice | Cuándo |
| --- | --- | --- | --- |
| El ejecutable de entrada | 64 MiB, un ELF AArch64 | `mdk check` (`E-SIZE`, `E-ARCH`, `E-NOT-ELF`) | antes de empaquetar |
| El manifiesto, la carátula | 64 KiB; 1 MiB y 1.024 píxeles de lado | el validador de MUN OS, a través de `mdk check` y `mdk pack` (`E-CARD-INVALID`) | antes de empaquetar |
| El árbol del contenido | 64 niveles, 65.536 entradas, 16 MiB de rutas | `mdk check` (`E-CONTENT-BOUNDS`), con un MUN OS que los declare | antes de empaquetar |
| El nombre del paquete | los nombres que una consola lista | `mdk check` (`E-PACKAGE-NAME`) | antes de empaquetar |
| El tamaño del paquete | al menos 8 MiB, en MiB enteros; lo elige la herramienta de MUN OS con sitio para las partidas cuando no se indica `size_mib` | `mdk check` (`E-PROJECT`), `mdk pack` | antes de empaquetar |
| Un guardado a través de la sesión | 64 KiB del JSON del juego | `mdk sim` responde `save_too_large` como una consola | mientras el juego se ejecuta |
| Guardados por carpeta | de 1 a 8 patrones, de 1 KiB a 8 MiB, 64 archivos, 8 carpetas | `mdk check` para la declaración; `mdk sim` para lo que se guarda | ambos |
| Un paquete MUN Shape | 32 MiB, 4 MiB por PNG, 1 MiB por WAV | la comprobación de Shape de MUN OS, a través de `mdk check` | antes de empaquetar |

## Lo que solo aplica una consola

Estos son de la consola, y nada en el devkit los aplica. Un juego que pasa
`mdk sim` no se ha medido contra ellos.

| Límite | Cifra | Qué ocurre en una consola |
| --- | --- | --- |
| El almacén de arranque | 128 MiB en RAM para una sesión: la copia del ejecutable, la carpeta de trabajo del juego y los guardados que se están escribiendo | una escritura que no cabe falla con `ENOSPC` |
| Memoria | 512 MiB (`linux-arm64-v0`), 2 GiB (`linux-arm64-gl-v0`), incluidos los búferes gráficos; provisional | el juego se termina |
| Tareas | 32, 64; provisional | un hilo o proceso nuevo falla con `EAGAIN` |
| `/dev/shm` | 128 MiB, 512 MiB; provisional | una escritura que no cabe falla con `ENOSPC` |
| La primera imagen | 120 s desde el arranque, donde la consola puede saberlo (`linux-arm64-gl-v0`) | la sesión termina como `no_image` |
| La biblioteca | 64 GiB por paquete; 256 paquetes por ubicación, 1.024 en total | los demás no se listan |

El almacén de arranque es el que un proyecto puede planificar. `mdk check`
dice lo que deja de él la copia del ejecutable. La carpeta de trabajo del
juego comparte ese sitio con los guardados que la consola está
escribiendo, así que un juego guarda ahí solo lo que necesita mientras se
ejecuta y no pone nada grande: los datos de solo lectura van en el
contenido, que se lee del paquete y no ocupa nada de ese sitio.

El simulador anota cuándo el juego dice que está listo (`ready`). Es la
palabra del propio juego, no la primera imagen que espera una consola, y
el simulador nunca termina una sesión por no mostrar ninguna.

*Provisional* es el término de MUN OS: una cifra de laboratorio, que se
fija midiendo en la consola antes de que una versión diga otra cosa. No
ajustes un juego al último megabyte de una de ellas.
