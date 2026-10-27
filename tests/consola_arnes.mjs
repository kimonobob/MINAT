/* Ejecuta la consola fuera del navegador y reporta qué se rompe.
 *
 * La consola es un archivo HTML con el motor de plantillas propio, así que
 * hasta ahora nada la probaba: sus fallas se descubrían en la pantalla de
 * un cliente. Node sí puede cargar la clase y llamar a renderVals() de
 * verdad, que es donde vivían los errores que se colaron ("ficha is not
 * defined", valores que no existían, huecos en blanco).
 *
 * Imprime un JSON que lee la prueba de pytest. No afirma nada por su
 * cuenta: solo reporta.
 */
import fs from 'node:fs';
import vm from 'node:vm';

const RUTA = process.argv[2];
const html = fs.readFileSync(RUTA, 'utf8');

const MARCA = '<script type="text/x-dc"';
const inicioEtiqueta = html.indexOf(MARCA);
const inicio = html.indexOf('>', inicioEtiqueta) + 1;
const fin = html.lastIndexOf('</script>');
const plantilla = html.slice(0, inicioEtiqueta);
const codigo = html.slice(inicio, fin);

/* Lo mínimo del navegador para que la clase se pueda instanciar. Si algo
   falta, renderVals revienta y eso es justo lo que queremos enterarnos. */
function contextoNuevo() {
  const ctx = {
    console,
    DCLogic: class { setState() {} forceUpdate() {} },
    fetch: () => new Promise(() => {}),
    localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
    document: { title: '', addEventListener() {}, querySelector: () => null },
    window: { location: { href: '', origin: 'http://localhost:8000' }, addEventListener() {} },
    setInterval: () => 0, clearInterval() {}, setTimeout: () => 0,
    navigator: { clipboard: { writeText: () => Promise.resolve() } },
    URL, Date, Math, JSON, Object, Array, String, Number, Boolean, RegExp, Intl, Error,
  };
  ctx.globalThis = ctx;
  vm.createContext(ctx);
  vm.runInContext(codigo + '\n;globalThis.__Componente = Component;', ctx);
  return ctx;
}

const reporte = { pantallas: {}, sinClave: [], sinTitulo: [], error: null };

try {
  /* 1. Las pantallas a las que se puede llegar. Se leen del propio archivo
        en vez de escribirlas acá: una lista a mano se queda vieja. */
  const pantallas = new Set(
    [...codigo.matchAll(/screen:\s*'([a-z]+)'/g)].map(m => m[1])
  );
  /* Las del menú salen SOLO del bloque navDef. Buscar `k: '...'` en todo el
     archivo traía también los periodos de Contabilidad (mes, semana, año),
     que no son pantallas y no llevan título. */
  const nav = codigo.slice(codigo.indexOf('const navDef = ['));
  for (const m of nav.slice(0, nav.indexOf('];')).matchAll(/\bk:\s*'([a-z]+)'/g)) {
    pantallas.add(m[1]);
  }

  /* 2. Las que tienen título. Sin título, `titulos[S][0]` revienta y la
        consola entera queda en blanco. */
  const bloque = codigo.slice(codigo.indexOf('const titulos = {'));
  const conTitulo = new Set(
    [...bloque.slice(0, bloque.indexOf('};')).matchAll(/^\s+([a-z]+):/gm)].map(m => m[1])
  );
  reporte.sinTitulo = [...pantallas].filter(p => !conTitulo.has(p)).sort();

  /* 3. renderVals() de verdad, pantalla por pantalla. */
  let valores = null;
  for (const p of [...pantallas].sort()) {
    const ctx = contextoNuevo();
    const inst = new ctx.__Componente();
    inst.state.screen = p;
    try {
      const v = inst.renderVals();
      reporte.pantallas[p] = { ok: true, valores: Object.keys(v).length };
      if (!valores) valores = v;
    } catch (e) {
      reporte.pantallas[p] = { ok: false, error: `${e.constructor.name}: ${e.message}` };
    }
  }

  /* 4. Cada {{ referencia }} de la plantilla contra los valores reales. */
  const bucles = new Set(
    [...plantilla.matchAll(/<sc-for[^>]*\bas="([^"]+)"/g)].map(m => m[1])
  );
  const refs = new Set();
  for (const m of plantilla.matchAll(/\{\{\s*([^}]+?)\s*\}\}/g)) {
    const e = m[1];
    if (['true', 'false', 'null'].includes(e)) continue;
    if (!/^[A-Za-z_$][\w$]*(\.[\w$]+)*$/.test(e)) continue;
    refs.add(e);
  }
  reporte.referencias = refs.size;
  if (valores) {
    for (const ref of [...refs].sort()) {
      const raiz = ref.split('.')[0];
      if (bucles.has(raiz)) continue;
      if (!(raiz in valores)) reporte.sinClave.push(ref);
    }
  }
} catch (e) {
  reporte.error = `${e.constructor.name}: ${e.message}`;
}

console.log(JSON.stringify(reporte, null, 1));
