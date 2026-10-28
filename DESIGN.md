---
name: MINAT
description: Interfaz de facturación clara y consistente para Caja y administración.
aprobada: "2026-10-28"
colors:
  azul-principal: "#1e2a44"
  azul-activo: "#3b82f6"
  azul-claro: "#22d3ee"
  gris-suave: "#e5e7eb"
  gris-oscuro: "#0f172a"
tonos-de-trabajo:
  azul-de-boton: "#2563eb"
  celeste: "#93c5fd"
  rojo-critico: "#dc2626"
typography:
  display:
    fontFamily: "Poppins, sans-serif"
    fontSize: "35px"
    fontWeight: 700
  body:
    fontFamily: "Poppins, sans-serif"
    fontSize: "14px"
    fontWeight: 400
    lineHeight: 1.5
rounded:
  sm: "4px"
  md: "4px"
components:
  button-primary:
    backgroundColor: "{tonos-de-trabajo.azul-de-boton}"
    textColor: "#ffffff"
    rounded: "{rounded.sm}"
  button-danger:
    backgroundColor: "{tonos-de-trabajo.rojo-critico}"
    textColor: "#ffffff"
    rounded: "{rounded.sm}"
  input:
    backgroundColor: "#ffffff"
    textColor: "{colors.gris-oscuro}"
    rounded: "{rounded.sm}"
---

# Design System: MINAT

## Overview

La identidad vigente es la que aprobó el dueño de MINAT el **28 de octubre de 2026**: azules y grises, letra Poppins y el quipu con los nudos en anillo. Reemplaza a la anterior (Montserrat, índigo, lavanda y dos rojos), que este archivo describía hasta esa fecha.

**Dónde está aplicada:** la consola (`app/web/consola/`). **Dónde falta:** la caja (`app/web/caja/`) y el tablero central (`app/web/central/`) siguen con Montserrat y la paleta anterior. Pasarlas es un trabajo aparte, que en la caja se prueba en la pantalla del local antes de publicarlo (y subiendo el `?v=` de sus archivos).

**Key Characteristics:**
- Una familia tipográfica: Poppins, servida localmente desde `app/web/marca/fonts/` (licencia OFL incluida), para que nada dependa de internet.
- Un marco en Azul Principal (barra lateral y cabecera) alrededor de una página Gris Suave con tarjetas blancas.
- El rojo no es de la marca: se reserva para lo crítico y lo rechazado.
- Bordes sólidos y esquinas de 4 px en vez de sombras.

## Colors

### La marca
- **Azul Principal** (#1e2a44): barra lateral, cabecera y texto fuerte. Letra blanca encima: 14,3:1.
- **Azul Activo** (#3b82f6): lo que se puede tocar, el anillo de foco y los acentos. Con letra blanca da 3,7:1: no alcanza para texto chico, por eso los botones usan el tono de trabajo de abajo.
- **Azul Claro** (#22d3ee): acentos sobre el Azul Principal (el nudo del menú, la barra de nudos de hoy).
- **Gris Suave** (#e5e7eb): el fondo de la página.
- **Gris Oscuro** (#0f172a): el texto. Sobre Gris Suave: 14,4:1.

### Tonos de trabajo
Salen de la marca y existen por contraste, no por gusto:
- **Azul de botón** (#2563eb): el fondo de las acciones principales. Letra blanca: 5,2:1.
- **Celeste** (#93c5fd): etiquetas y texto secundario sobre el Azul Principal (7,9:1), y botones secundarios con letra Azul Principal.
- **Rojo crítico** (#dc2626): la etiqueta "Crítica", la cuerda de las alertas graves, los rechazos y las acciones que destruyen.

### Named Rules
**The Red Has a Job Rule.** El rojo dice "crítico" o "rechazado" y nada más. Si aparece en adornos, deja de significar eso.

## Typography

**Display, Body y Label:** Poppins (Regular, Medium, SemiBold y Bold, archivos locales, con respaldo sans-serif). También para importes, fechas, RUC y códigos.

### Hierarchy
- **Display** (700, 35 px): nombre MINAT.
- **Headline** (600–700, 16–22 px): nombre de pantalla o cifra que guía la lectura.
- **Title** (600, 13–16 px): encabezados de grupos y contenido.
- **Body** (400, 14 px, 1,5): texto operativo y controles.
- **Label** (600–700, 9,5–12 px): etiquetas en mayúsculas con espaciado; en superficies nuevas, al menos 11 px cuando la etiqueta sea funcional.

## Layout

La consola organiza la navegación a la izquierda y el contenido en el área principal; a menos de 1000 px pasa a una barra de navegación horizontal en Azul Principal y apila las áreas. Caja y Central conservan sus puntos de quiebre.

## Elevation & Depth

Sin sombras ni elevación: los paneles se separan con borde de 1 px (#d1d5db) y espacio. Sin desenfoque ni color semitransparente.

## Shapes

Esquinas de 4 px en controles, etiquetas, campos y paneles. Líneas de 1 px; el foco usa un contorno sólido de 2 px.

## Components

### Buttons
- **Primary:** Azul de botón con letra blanca. Al pasar encima, celeste con letra Azul Principal.
- **Secondary:** celeste con letra Azul Principal.
- **Destructive:** Rojo crítico con letra blanca.
- **Focus:** contorno Azul Activo de 2 px.

### Chips
- **Gravedad:** "Crítica" rellena de rojo; "Grave" con borde rojo; "Media" celeste; "Leve" con borde celeste.
- **Estado de una alerta:** "Nueva" con borde Azul Principal; asignada, celeste; pospuesta, borde celeste.

### Cards / Containers
- **Background:** blanco sobre Gris Suave.
- **Border:** 1 px sólido #d1d5db; las alertas llevan además una cuerda de 5 px a la izquierda, del color de su gravedad.

### Navigation
- **Barra lateral:** Azul Principal con letra blanca. Un hilo celeste baja por el menú, como una cuerda del quipu.
- **Activa:** Azul de botón con letra blanca y un nudo Azul Claro sobre el hilo.

## Do's and Don'ts

### Do:
- **Do** sirve Poppins desde `app/web/marca/fonts/`.
- **Do** usa Gris Oscuro sobre blanco o Gris Suave para el texto normal.
- **Do** reserva el rojo para lo crítico y lo rechazado.
- **Do** comprueba el contraste de un color nuevo antes de usarlo como letra.

### Don't:
- **Don't** pongas letra chica blanca sobre Azul Activo (3,7:1): usa el Azul de botón.
- **Don't** uses sombras, degradados, vidrio ni transparencias decorativas.
- **Don't** mezcles otra familia tipográfica con Poppins en la consola.
