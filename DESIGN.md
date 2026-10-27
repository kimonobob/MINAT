---
name: MINAT
description: Interfaz de facturación clara y consistente para Caja y administración.
colors:
  space-indigo: "#2b2d42"
  lavender-grey: "#8d99ae"
  platinum: "#edf2f4"
  strawberry-red: "#ef233c"
  flag-red: "#d90429"
typography:
  display:
    fontFamily: "Montserrat, sans-serif"
    fontSize: "35px"
    fontWeight: 700
  body:
    fontFamily: "Montserrat, sans-serif"
    fontSize: "14px"
    fontWeight: 400
    lineHeight: 1.5
rounded:
  sm: "4px"
  md: "4px"
components:
  button-primary:
    backgroundColor: "{colors.space-indigo}"
    textColor: "{colors.platinum}"
    rounded: "{rounded.sm}"
  button-danger:
    backgroundColor: "{colors.flag-red}"
    textColor: "{colors.platinum}"
    rounded: "{rounded.sm}"
  input:
    backgroundColor: "{colors.platinum}"
    textColor: "{colors.space-indigo}"
    rounded: "{rounded.sm}"
---

# Design System: MINAT

## Overview

**Creative North Star: “Tinta y papel, sin efectos.”**

MINAT usa una interfaz de trabajo sobria y directa. Montserrat mantiene una sola voz tipográfica en Caja, Central y Consola. La jerarquía viene del tamaño, el peso y el espacio; los datos y controles conservan formas familiares.

Las superficies son opacas y planas. El fondo y los paneles usan Platinum; líneas Lavender Grey separan grupos; Space Indigo lleva la navegación, el texto y las acciones principales. Los dos rojos tienen usos puntuales y reconocibles. No se agregan degradados, transparencias ni sombras.

**Key Characteristics:**
- Una familia tipográfica: Montserrat, servida localmente.
- Cinco colores opacos con funciones definidas.
- Bordes sólidos y esquinas de 4 px en vez de sombras.
- Caja y administración con la misma prioridad visual.

## Colors

La paleta combina tinta azul oscura, gris lavanda y un fondo frío claro; los rojos se reservan para atención y foco.

### Primary
- **Space Indigo** (#2b2d42): texto, navegación activa y acciones principales.

### Secondary
- **Lavender Grey** (#8d99ae): bordes, divisores y estados secundarios. Para texto pequeño se combina con Space Indigo, no se coloca solo sobre Platinum.

### Tertiary
- **Strawberry Red** (#ef233c): anillo de foco visible y acentos de interacción que no llevan texto.
- **Flag Red** (#d90429): texto de rechazo y acciones destructivas sobre fondo Platinum.

### Neutral
- **Platinum** (#edf2f4): fondo de aplicación, paneles, campos y texto sobre Space Indigo o Flag Red.

### Named Rules
**The Five-Color Rule.** Usa los cinco valores de paleta definidos; evita introducir tonos auxiliares.

**The Red Has a Job Rule.** Flag Red comunica rechazo o acción destructiva. Strawberry Red marca el foco del teclado.

## Typography

**Display Font:** Montserrat (archivo variable local, con respaldo sans-serif)
**Body Font:** Montserrat (archivo variable local, con respaldo sans-serif)
**Label/Mono Font:** Montserrat; también se usa para importes, fechas, RUC y códigos.

**Character:** Montserrat conserva una lectura familiar y pareja entre tareas, cifras y formularios. No se mezcla con una familia monoespaciada ni con otra fuente de titulares.

### Hierarchy
- **Display** (700, 35 px): nombre MINAT y títulos de mayor peso.
- **Headline** (600–700, 16–22 px): nombre de pantalla, sección o cifra que guía la lectura.
- **Title** (600, 13–16 px): encabezados de grupos y contenido.
- **Body** (400, 14 px, 1.5): texto operativo y controles.
- **Label** (400–600, 10–12 px en plantillas existentes): etiquetas y metadatos compactos. Para nuevas superficies, usa al menos 11 px cuando la etiqueta sea funcional.

### Named Rules
**The One-Font Rule.** Mantén Montserrat en todas las superficies, incluyendo cifras, etiquetas, botones y la marca.

## Layout

Caja presenta el pedido y el recibo térmico en dos columnas; a menos de 900 px se apilan. Central usa una lista de negocios con campos ordenados para comparar su estado. Consola organiza la navegación a un lado y el contenido en el área principal; en ventanas estrechas cambia a navegación móvil y apila las áreas. Conserva los puntos de quiebre propios de cada pantalla.

## Elevation & Depth

La interfaz no usa sombras ni elevación. Los límites de los paneles, campos y barras se marcan con líneas sólidas Lavender Grey o Space Indigo. No simules profundidad con halo, desenfoque ni color semitransparente.

### Named Rules
**The Flat Surface Rule.** Usa fondo opaco, borde sólido y separación por espacio; no añadas sombras.

## Shapes

Las esquinas visibles usan radio de 4 px. Los controles, etiquetas, campos y paneles comparten esa forma compacta. Las líneas son de 1 px salvo los indicadores de foco, que usan un contorno sólido de 2 px.

## Components

### Buttons
- **Shape:** esquinas compactas (4 px).
- **Primary:** Space Indigo con texto Platinum.
- **Destructive:** Flag Red con texto Platinum.
- **Hover / Focus:** el foco de teclado usa un contorno Strawberry Red sólido; los estados hover cambian a colores de la paleta sin opacidad.

### Chips
- **Style:** fondo Platinum, texto Space Indigo y borde Lavender Grey.
- **State:** el estado se indica con texto y un borde; Flag Red se reserva para rechazo o una acción destructiva.

### Cards / Containers
- **Corner Style:** 4 px.
- **Background:** Platinum.
- **Shadow Strategy:** ninguna; se separan con borde Lavender Grey.
- **Border:** 1 px sólido.

### Inputs / Fields
- **Style:** fondo Platinum, texto Space Indigo y borde sólido.
- **Focus:** contorno Strawberry Red de 2 px.
- **Disabled:** usa un relleno Lavender Grey opaco y conserva texto Space Indigo.

### Navigation
- **Style:** Montserrat sobre Platinum.
- **Active:** fondo Space Indigo y texto Platinum.
- **Responsive:** Consola pasa de barra lateral a navegación móvil; Caja y Central apilan su contenido en pantallas pequeñas.

## Do's and Don'ts

### Do:
- **Do** sirve Montserrat desde `app/web/marca/fonts/` para que Caja no dependa de Internet.
- **Do** usa Space Indigo sobre Platinum para el texto normal.
- **Do** reserva Strawberry Red para un foco visible y Flag Red para rechazos o acciones destructivas.
- **Do** separa las superficies con bordes de 1 px y espacio.

### Don't:
- **Don't** uses transparencia, opacidad decorativa, desenfoque, vidrio, degradados o sombras.
- **Don't** mezcles otra familia tipográfica con Montserrat.
- **Don't** uses Lavender Grey como texto pequeño sobre Platinum.
- **Don't** añadas colores fuera de esta paleta a las interfaces.
