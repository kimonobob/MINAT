/* ═══════════════════════════════════════════════════════════════════════
   El quipu: el símbolo de MINAT y su gesto.

   Tres cuerdas, cuatro nudos. No es un adorno con forma de logo: es la
   misma idea que hace el sistema. Un quipu registraba cuentas con nudos, y
   un nudo hecho ya no se discute — que es exactamente lo que pasa cuando
   SUNAT acepta un comprobante.

   De ahí sale el gesto de la marca, y es lo único que hay que entender
   para usar esto bien:

       Emitido      cuerda suelta        el número se gastó, nada más
       Enviado      lazada a medias      viajó, todavía sin respuesta
       Aceptado     NUDO HECHO           ya no se discute
       Rechazado    cuerda cortada       no existió como comprobante

   El estado se dice con la FORMA, y el color solo acompaña. Un panel que
   distingue estados nada más que por color se vuelve ilegible impreso en
   blanco y negro, y no existe para quien no separa el verde del rojo.
   ═══════════════════════════════════════════════════════════════════════ */

const Quipu = (() => {

  /* La marca. Sobre retícula de 54, que es donde los nudos caen alineados
     con las cuerdas. Por debajo de 20 px los nudos se empastan y hay que
     usar la versión de una sola cuerda. */
  function marca(tamano = 32, colorCuerda = '#2B2D42', colorFondo = '#EDF2F4') {
    const g = 3.4 * (54 / 54);
    return `<svg width="${tamano}" height="${tamano}" viewBox="0 0 54 54" aria-hidden="true" style="flex:none">
      <path d="M5 11 H49" stroke="${colorFondo}" stroke-width="${g}" stroke-linecap="round"/>
      <path d="M15 11 V40" stroke="${colorCuerda}" stroke-width="${g}" stroke-linecap="round"/>
      <path d="M27 11 V47" stroke="${colorCuerda}" stroke-width="${g}" stroke-linecap="round"/>
      <path d="M39 11 V33" stroke="${colorCuerda}" stroke-width="${g}" stroke-linecap="round"/>
      <circle cx="15" cy="27" r="4.6" fill="#2b2d42" stroke="${colorFondo}" stroke-width="3.2"/>
      <circle cx="27" cy="24" r="4.6" fill="#2b2d42" stroke="${colorFondo}" stroke-width="3.2"/>
      <circle cx="27" cy="38" r="4.6" fill="#2b2d42" stroke="${colorFondo}" stroke-width="3.2"/>
      <circle cx="39" cy="27" r="4.6" fill="#2b2d42" stroke="${colorFondo}" stroke-width="3.2"/>
    </svg>`;
  }

  /* Los cuatro nudos del gesto, en pequeño, para ir al lado de un folio.
     Cada uno es una cuerda distinta, no el mismo dibujo pintado de otro
     color: eso es lo que hace que se distingan sin ver el color. */
  const NUDOS = {
    emitido: (c) =>
      `<path d="M11 3 V17" stroke="${c}" stroke-width="2.6" stroke-linecap="round"/>`,
    enviado: (c) =>
      `<path d="M11 3 V13" stroke="${c}" stroke-width="2.6" stroke-linecap="round"/>` +
      `<path d="M6.6 16.4 Q11 11.6 15.4 16.4" fill="none" stroke="${c}" stroke-width="2.6" stroke-linecap="round"/>`,
    aceptado: (c) =>
      `<path d="M11 3 V12" stroke="${c}" stroke-width="2.6" stroke-linecap="round"/>` +
      `<circle cx="11" cy="17" r="4.2" fill="none" stroke="${c}" stroke-width="2.6"/>`,
    rechazado: (c) =>
      `<path d="M11 3 V9" stroke="${c}" stroke-width="2.6" stroke-linecap="round"/>` +
      `<path d="M11 15 V21" stroke="${c}" stroke-width="2.6" stroke-linecap="round"/>`
  };

  const COLOR = {
    emitido:   '#2B2D42',
    enviado:   '#2B2D42',
    aceptado:  '#2B2D42',
    rechazado: '#D90429'
  };

  const ROTULO = {
    emitido:   'Emitido',
    enviado:   'En camino',
    aceptado:  'Aceptado',
    rechazado: 'Rechazado'
  };

  /* Cómo llama MINAT a cada estado, traducido al gesto.
     `aceptado_con_observaciones` va como aceptado a propósito: el nudo se
     ató. Las observaciones son otra conversación y tienen su propio sitio;
     mezclarlas acá haría que un comprobante válido pareciera un problema. */
  function normalizar(estado) {
    const e = String(estado || '').toLowerCase();
    if (e.startsWith('acept')) return 'aceptado';
    if (e.startsWith('rechaz')) return 'rechazado';
    if (e.startsWith('pend') || e.startsWith('proces') || e.startsWith('envi')) return 'enviado';
    return 'emitido';
  }

  function nudo(estado, tamano = 22) {
    const e = normalizar(estado);
    const c = COLOR[e];
    return `<svg width="${tamano * 22 / 24}" height="${tamano}" viewBox="0 0 22 24" aria-hidden="true">${NUDOS[e](c)}</svg>`;
  }

  /* La pastilla completa: nudo + palabra. Es lo que va en una tabla de
     comprobantes, y lo que hace que el estado se lea de un vistazo desde
     el otro lado del mostrador. */
  function estado(valor, rotulo) {
    const e = normalizar(valor);
    return `<span class="m-estado m-estado--${e}">${nudo(e, 20)}${rotulo || ROTULO[e]}</span>`;
  }

  /* El bloqueo de marca: quipu + palabra, para una cabecera. */
  function bloqueo(tamano = 30, sobreOscuro = false) {
    const cuerda = sobreOscuro ? '#8D99AE' : '#2B2D42';
    const fondo = sobreOscuro ? '#2b2d42' : '#EDF2F4';
    return `<span style="display:inline-flex;align-items:center;gap:9px">
      ${marca(tamano, cuerda, fondo)}
      <span class="m-titular" style="font-size:${Math.round(tamano * 0.62)}px;color:${sobreOscuro ? '#EDF2F4' : '#2b2d42'}">minat</span>
    </span>`;
  }

  return { marca, nudo, estado, bloqueo, normalizar, ROTULO };
})();

if (typeof module !== 'undefined') module.exports = Quipu;
