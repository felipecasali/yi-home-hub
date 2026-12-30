// O que as telas Ao vivo e Gravacoes usam juntas: horarios, icones e a lista de movimentos.
const $ = id => document.getElementById(id);
const TIPOS = {motion_start: ['Movimento', 'movimentos'], human: ['Pessoa', 'pessoas'], vehicle: ['Veículo', 'veículos'],
  animal: ['Animal', 'animais']};
const JUNTAR_MS = 180e3;  // movimentos com menos que isso entre eles viram um item so
const dois = n => String(n).padStart(2, '0');
const textoDia = d => `${d.getFullYear()}-${dois(d.getMonth() + 1)}-${dois(d.getDate())}`;
const textoHora = (t, seg = true) => { const d = new Date(t);
  return `${dois(d.getHours())}:${dois(d.getMinutes())}` + (seg ? ':' + dois(d.getSeconds()) : ''); };
const titulo = nome => nome.charAt(0).toUpperCase() + nome.slice(1).replace(/[-_]/g, ' ');
const icone = p => `<svg class="i" viewBox="0 0 24 24" aria-hidden="true">${p}</svg>`;
const ALTO = '<path d="M4 9v6h4l5 4V5L8 9z"/>';
const SOM = icone(ALTO + '<path d="M17 9a4 4 0 0 1 0 6M19.5 6.5a8 8 0 0 1 0 11"/>');
const MUDO = icone(ALTO + '<path d="M17 10l4 4M21 10l-4 4"/>');

// Cada linha do arquivo do dia: "segundos camera tipo".
const lerEventos = (texto, cam) => texto.split('\n').map(l => l.split(' ')).filter(l => l[1] === cam)
  .map(l => ({t: l[0] * 1000, tipo: TIPOS[l[2]] ? l[2] : 'motion_start'}));

function juntar(eventos) {
  const grupos = [];
  for (const e of eventos) {
    const u = grupos.at(-1);
    if (u && e.t - u.ate < JUNTAR_MS) {
      u.ate = e.t; u.n++;
      if (u.tipo === 'motion_start') u.tipo = e.tipo;
      else if (e.tipo !== 'motion_start' && e.tipo !== u.tipo) u.misto = true;
    } else grupos.push({t: e.t, ate: e.t, n: 1, tipo: e.tipo});
  }
  return grupos;
}

// A foto e a que o hub guarda no comeco do movimento. Os antigos nao tem: fica o icone.
function itemMovimento(g, cam, elemento) {
  const de = textoHora(g.t, false), ate = textoHora(g.ate, false);
  elemento.className = 'mov';
  elemento.innerHTML = `<span class="mini">${icone('<circle cx="13" cy="4" r="2"/><path d="M7 21l3-6 3 2v4M10 15l1-6 4 3h3M11 9l-4 2v3"/>')}</span>
    <span><b>${de}${ate === de ? '' : ' a ' + ate}</b><span class="fraco">${
      g.n === 1 ? TIPOS[g.tipo][0] : g.n + ' ' + TIPOS[g.misto ? 'motion_start' : g.tipo][1]}</span></span>${icone('<path d="M9 5l7 7-7 7"/>')}`;
  const foto = new Image(), url = `historico/eventos/${textoDia(new Date(g.t))}/${g.t / 1000}_${encodeURIComponent(cam)}.jpg`;
  foto.alt = '';
  foto.loading = 'lazy';
  let tentativas = Date.now() - g.t < 60e3 ? 3 : 0;  // a foto chega um pouco depois da anotacao
  foto.onerror = () => {
    foto.style.visibility = 'hidden';
    if (tentativas-- > 0) setTimeout(() => { foto.src = url + '?' + tentativas; }, 8000);
  };
  foto.onload = () => { foto.style.visibility = ''; };
  foto.src = url;
  elemento.querySelector('.mini').append(foto);
  return elemento;
}
