/* ─────────────────────────────────────────────────────────────────────────────────
   Baixador — o que a janela faz
   Conversa com o Python por window.pywebview.api (os métodos da classe Api, no
   baixador.py). Os downloads acontecem lá; aqui a lista é consultada algumas vezes
   por segundo e redesenhada quando algo muda.
   ───────────────────────────────────────────────────────────────────────────────── */

"use strict";

// ─── Ícones (desenhos fixos; nunca levam texto vindo de fora) ──────────────────────

const ICONES = {
  cancelar: '<svg viewBox="0 0 24 24"><path d="M6.5 6.5l11 11M17.5 6.5l-11 11"/></svg>',
  abrir:    '<svg viewBox="0 0 24 24"><path d="M7.5 5v14l11-7z"/></svg>',
  pasta:    '<svg viewBox="0 0 24 24"><path d="M3 7.5A2.5 2.5 0 0 1 5.5 5H9l2 2h7.5A2.5 2.5 0 0 1 21 9.5v8a2.5 2.5 0 0 1-2.5 2.5h-13A2.5 2.5 0 0 1 3 17.5z"/></svg>',
  denovo:   '<svg viewBox="0 0 24 24"><path d="M4.5 12a7.5 7.5 0 1 0 2.2-5.3"/><path d="M4.5 4.5v4h4"/></svg>',
  ok:       '<svg viewBox="0 0 24 24"><path d="m5 12.5 4.5 4.5L19 7.5"/></svg>',
  erro:     '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M12 7.5v5.5M12 16.5h.01"/></svg>',
  video:    '<svg viewBox="0 0 24 24"><rect x="3" y="5" width="18" height="14" rx="2.5"/><path d="m10 9.5 4.5 2.5-4.5 2.5z"/></svg>',
  audio:    '<svg viewBox="0 0 24 24"><path d="M9 18V6l11-2v12"/><circle cx="6.5" cy="18" r="2.5"/><circle cx="17.5" cy="16" r="2.5"/></svg>',
  gif:      '<svg viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="2.5"/><circle cx="9" cy="9.5" r="1.5"/><path d="m21 15-4.5-4.5L7 20"/></svg>',
  legendar: '<svg viewBox="0 0 24 24"><rect x="3" y="4.5" width="18" height="15" rx="2.5"/><path d="M7 15h4M13.5 15H17M7 11.5h2.5M12 11.5h5"/></svg>',
};

// vídeo do computador que vira áudio: o desenho é o mesmo do áudio
ICONES.converter = ICONES.audio;

// as abas e o painel de cada uma
const ABAS = ["internet", "computador", "legenda"];

// situações em que o download ainda não terminou
const ATIVOS = new Set(["fila", "comecando", "baixando", "convertendo", "processando"]);

// situações em que a barra mostra a porcentagem
const COM_PORCENTAGEM = new Set(["baixando", "convertendo"]);

const estado = {
  versao: -1,            // versão da lista que está desenhada
  aba: "internet",       // "internet", "computador" ou "legenda"
  tipo: "video",         // "video" ou "audio"
  formatoGif: "gif",     // "gif" ou "mp4"
  ativos: false,         // tem download em andamento?
  elementos: new Map(),  // número do download -> <li> na lista
};

const $ = (seletor) => document.querySelector(seletor);
const api = () => window.pywebview.api;
const maiuscula = (texto) => texto.charAt(0).toUpperCase() + texto.slice(1);


// ─── Começo ────────────────────────────────────────────────────────────────────────

if (window.pywebview && window.pywebview.api && window.pywebview.api.iniciar) {
  iniciar();
} else {
  window.addEventListener("pywebviewready", iniciar, { once: true });
}

async function iniciar() {
  const config = await api().iniciar();

  estado.tipo = config.tipo;
  estado.formatoGif = config.formato_gif;
  $("#qualidade").value = config.qualidade;
  $("#formato-audio").value = config.formato_audio;
  preencherModelos(config.modelos_legenda, config.modelo_legenda);
  $("#idioma-legenda").value = config.idioma_legenda;
  preencherTraducoes(config.tradutores, config.traducao_legenda);
  $("#embutir-legenda").checked = config.embutir_legenda;
  $("#pasta").textContent = config.pasta;
  $("#pasta").title = config.pasta;
  preencherNavegadores(config.navegadores, config.navegador);

  ligarEventos();
  atualizarOpcoes();
  acompanhar();
  $("#link").focus();

  carregarVersoes(config.versao);
  verificarAtualizacao();
}

function ligarEventos() {
  // abas: link da internet, ou vídeo do computador (áudio ou legenda)
  $("#abas").addEventListener("click", (e) => {
    const aba = e.target.closest("button");
    if (aba) mostrarAba(aba.dataset.aba);
  });

  // link e opções
  $("#link").addEventListener("input", () => {
    esconderMensagem();
    atualizarOpcoes();
  });
  $("#link").addEventListener("keydown", (e) => {
    if (e.key === "Enter") baixar();
  });
  $("#colar").addEventListener("click", colar);
  $("#baixar").addEventListener("click", baixar);

  $("#tipos").addEventListener("click", (e) => {
    const botao = e.target.closest("button");
    if (!botao) return;
    estado.tipo = botao.dataset.tipo;
    atualizarOpcoes();
    salvarPreferencias();
  });
  $("#formatos-gif").addEventListener("click", (e) => {
    const botao = e.target.closest("button");
    if (!botao) return;
    estado.formatoGif = botao.dataset.formato;
    atualizarOpcoes();
    salvarPreferencias();
  });
  $("#qualidade").addEventListener("change", salvarPreferencias);

  $("#usar-trecho").addEventListener("change", () => {
    atualizarOpcoes();
    if ($("#usar-trecho").checked) $("#trecho-inicio").focus();
  });
  for (const campo of [$("#trecho-inicio"), $("#trecho-fim")]) {
    campo.addEventListener("keydown", (e) => {
      if (e.key === "Enter") baixar();
    });
  }

  // vídeos do computador (o clique no botão também chega aqui); a Api sabe a aba
  // aberta e decide se eles viram áudio ou legenda
  for (const area of document.querySelectorAll(".area-soltar")) {
    area.addEventListener("click", escolherVideos);
  }
  $("#formato-audio").addEventListener("change", salvarPreferencias);
  $("#modelo-legenda").addEventListener("change", salvarPreferencias);
  $("#idioma-legenda").addEventListener("change", salvarPreferencias);
  $("#traducao-legenda").addEventListener("change", salvarPreferencias);
  $("#embutir-legenda").addEventListener("change", salvarPreferencias);

  // lista de downloads
  $("#tarefas").addEventListener("click", aoClicarNaTarefa);
  $("#tarefas").addEventListener("dblclick", (e) => {
    const tarefa = e.target.closest('.tarefa[data-estado="concluido"]');
    if (tarefa && !e.target.closest("button")) api().abrir(Number(tarefa.dataset.id));
  });
  $("#limpar").addEventListener("click", async () => {
    await api().limpar_terminados();
    acompanhar();
  });

  // rodapé e faixa de atualização
  $("#abrir-pasta").addEventListener("click", () => api().abrir_pasta());
  $("#atualizar").addEventListener("click", atualizar);
  $("#atualizar-agora").addEventListener("click", atualizar);

  // configurações
  $("#abrir-configuracoes").addEventListener("click", () => {
    $("#configuracoes").showModal();
  });
  $("#fechar-configuracoes").addEventListener("click", () => {
    $("#configuracoes").close();
  });
  $("#trocar-pasta").addEventListener("click", trocarPasta);
  $("#navegador").addEventListener("change", salvarPreferencias);
  $("#abrir-registro").addEventListener("click", () => api().abrir_registro());

  // fechar com download em andamento
  $("#continuar").addEventListener("click", () => $("#confirmar-saida").close());
  $("#sair").addEventListener("click", () => api().sair());

  // clicar fora de um diálogo fecha ele
  for (const dialogo of document.querySelectorAll("dialog")) {
    dialogo.addEventListener("click", (e) => {
      const r = dialogo.getBoundingClientRect();
      const fora = e.clientX < r.left || e.clientX > r.right ||
                   e.clientY < r.top || e.clientY > r.bottom;
      if (fora) dialogo.close();
    });
  }

  // Ctrl+V em qualquer lugar cola no campo do link
  document.addEventListener("keydown", (e) => {
    const digitando = e.target.matches("input, select, textarea");
    const comDialogo = document.querySelector("dialog[open]");
    if (e.ctrlKey && e.key.toLowerCase() === "v" && !digitando && !comDialogo) {
      mostrarAba("internet");
      $("#link").focus();
      $("#link").select();
    }
  });

  // arrastar para a janela: arquivos viram áudio (ou legenda, na aba de legendas);
  // links vão para o campo do link
  document.addEventListener("dragover", (e) => {
    e.preventDefault();
    if (!temArquivos(e)) return;
    e.dataTransfer.dropEffect = "copy";
    mostrarSoltar();
  });
  document.addEventListener("dragleave", (e) => {
    // relatedTarget é onde o mouse entrou; vazio = saiu da janela
    if (!e.relatedTarget) esconderSoltar();
  });
  // enquanto arrasta, o mouse não manda "mousemove": se mandou, o arrastar acabou
  // (por exemplo, quando a pessoa aperta Esc)
  document.addEventListener("mousemove", esconderSoltar);
  document.addEventListener("drop", (e) => {
    e.preventDefault();
    esconderSoltar();

    // os caminhos dos arquivos só o Python recebe (veja _ao_soltar no baixador.py)
    if (temArquivos(e)) return;

    const texto = e.dataTransfer.getData("text/uri-list") ||
                  e.dataTransfer.getData("text/plain");
    const links = texto.split(/\r?\n/).filter((l) => l && !l.startsWith("#"));
    if (links.length) {
      mostrarAba("internet");
      $("#link").value = links.join(" ");
      esconderMensagem();
      atualizarOpcoes();
      $("#link").focus();
    }
  });
}

function mostrarAba(aba) {
  if (aba !== estado.aba) api().definir_aba(aba);  // sem esperar a resposta
  estado.aba = aba;
  for (const botao of $("#abas").children) {
    botao.setAttribute("aria-selected", botao.dataset.aba === aba);
  }
  for (const nome of ABAS) {
    $(`#painel-${nome}`).hidden = aba !== nome;
    $(`#vazio-${nome}`).hidden = aba !== nome;
  }
}


// ─── Link e opções ─────────────────────────────────────────────────────────────────

function hostDoLink(link) {
  try {
    const completo = /^[a-z][a-z0-9+.-]*:\/\//i.test(link) ? link : "https://" + link;
    return new URL(completo).hostname.toLowerCase();
  } catch {
    return "";
  }
}

function ehGiphy(link) {
  const host = hostDoLink(link);
  return /(^|\.)giphy\.com$/.test(host) || /(^|\.)gph\.is$/.test(host);
}

function temPlaylist(link) {
  return /[?&]list=/.test(link) || /\/(playlist|sets|album)\b/i.test(link);
}

function analisarLinks() {
  const links = $("#link").value.split(/\s+/).filter(Boolean);
  return {
    giphy: links.length > 0 && links.every(ehGiphy),
    playlist: links.some(temPlaylist),
  };
}

/** Mostra só as opções que fazem sentido para o link colado. */
function atualizarOpcoes() {
  const { giphy, playlist } = analisarLinks();

  $("#tipos").hidden = giphy;
  $("#formatos-gif").hidden = !giphy;
  for (const botao of $("#tipos").children) {
    botao.setAttribute("aria-checked", botao.dataset.tipo === estado.tipo);
  }
  for (const botao of $("#formatos-gif").children) {
    botao.setAttribute("aria-checked", botao.dataset.formato === estado.formatoGif);
  }

  $("#caixa-qualidade").hidden = giphy || estado.tipo !== "video";
  $("#extras").hidden = giphy;
  $("#campos-trecho").hidden = !$("#usar-trecho").checked;
  $("#caixa-playlist").hidden = !playlist;
}

async function colar() {
  // vários links, um por linha, viram uma linha só (o campo não aceita quebras)
  const texto = (await api().colar()).split(/\s+/).filter(Boolean).join(" ");
  if (!texto) {
    mostrarMensagem("Não tem nada copiado. Copie o link (Ctrl+C) e tente de novo.");
    return;
  }
  $("#link").value = texto;
  esconderMensagem();
  atualizarOpcoes();
  $("#link").focus();
}

async function baixar() {
  const botao = $("#baixar");
  if (botao.disabled) return;
  botao.disabled = true;

  try {
    const { giphy } = analisarLinks();
    const resposta = await api().adicionar({
      links: $("#link").value,
      tipo: estado.tipo,
      qualidade: $("#qualidade").value,
      formato_gif: estado.formatoGif,
      trecho: $("#usar-trecho").checked && !giphy,
      inicio: $("#trecho-inicio").value,
      fim: $("#trecho-fim").value,
      playlist: $("#playlist").checked && !$("#caixa-playlist").hidden,
    });
    if (resposta.erro) {
      mostrarMensagem(resposta.erro);
      return;
    }

    // pronto para o próximo link (o trecho é de cada vídeo, então também limpa)
    $("#link").value = "";
    $("#playlist").checked = false;
    $("#usar-trecho").checked = false;
    $("#trecho-inicio").value = "";
    $("#trecho-fim").value = "";
    esconderMensagem();
    atualizarOpcoes();
    acompanhar();
  } finally {
    botao.disabled = false;
    $("#link").focus();
  }
}

function salvarPreferencias() {
  api().salvar_preferencias({
    tipo: estado.tipo,
    qualidade: $("#qualidade").value,
    formato_gif: estado.formatoGif,
    formato_audio: $("#formato-audio").value,
    navegador: $("#navegador").value,
    modelo_legenda: $("#modelo-legenda").value,
    idioma_legenda: $("#idioma-legenda").value,
    traducao_legenda: $("#traducao-legenda").value,
    embutir_legenda: $("#embutir-legenda").checked,
  });
}

function mostrarMensagem(texto) {
  const mensagem = $("#mensagem");
  mensagem.innerHTML = ICONES.erro;
  mensagem.append(texto);
  mensagem.hidden = false;
}

function esconderMensagem() {
  $("#mensagem").hidden = true;
}


// ─── Vídeos do computador (viram áudio ou ganham legenda) ──────────────────────────

let escolhendo = false;

async function escolherVideos() {
  // um clique duplo não abre duas janelas de escolher arquivo
  if (escolhendo) return;
  escolhendo = true;
  try {
    const resposta = await api().escolher_videos();
    if (estado.aba === "legenda") {
      avisarLegendas(resposta.ids.length);
    } else {
      avisarConversoes(resposta.ids.length, $("#formato-audio").value.toUpperCase());
    }
    acompanhar();
  } finally {
    escolhendo = false;
  }
}

function avisarConversoes(quantidade, formato) {
  if (quantidade === 1) {
    mostrarAviso(`O vídeo entrou na fila para virar ${formato}.`);
  } else if (quantidade > 1) {
    mostrarAviso(`${quantidade} vídeos entraram na fila para virar ${formato}.`);
  }
}

function avisarLegendas(quantidade) {
  if (quantidade === 1) {
    mostrarAviso("O vídeo entrou na fila para ganhar legenda.");
  } else if (quantidade > 1) {
    mostrarAviso(`${quantidade} vídeos entraram na fila para ganhar legenda.`);
  }
}

/** As opções de precisão, dizendo quanto baixa enquanto o modelo não foi baixado. */
function preencherModelos(modelos, escolhido) {
  const nomes = { small: "Rápida", medium: "Mais precisa (mais lenta)" };
  const opcoes = Object.entries(modelos).map(([valor, modelo]) =>
    new Option((nomes[valor] || valor) + quantoBaixa(modelo), valor));
  $("#modelo-legenda").replaceChildren(...opcoes);
  $("#modelo-legenda").value = escolhido;
}

/** As opções de tradução; português e espanhol baixam um tradutor na primeira vez
    (o inglês é o próprio Whisper que faz). */
function preencherTraducoes(tradutores, escolhida) {
  const nomes = { "": "Idioma da fala", pt: "Português", en: "Inglês", es: "Espanhol" };
  const opcoes = Object.entries(nomes).map(([valor, nome]) => {
    const tradutor = tradutores[valor];  // o inglês e o "Idioma da fala" não têm
    return new Option(nome + (tradutor ? quantoBaixa(tradutor) : ""), valor);
  });
  $("#traducao-legenda").replaceChildren(...opcoes);
  $("#traducao-legenda").value = escolhida;
}

/** " · baixa 464 MB" enquanto não foi baixado; nada depois. */
function quantoBaixa({ pronto, tamanho_mb }) {
  if (pronto) return "";
  // MB "do Windows", como a barra de download: 1 GB = 1024 MB
  const tamanho = tamanho_mb >= 1000
    ? `${(tamanho_mb / 1024).toFixed(1).replace(".", ",")} GB`
    : `${tamanho_mb} MB`;
  return ` · baixa ${tamanho}`;
}

function temArquivos(e) {
  return Array.from(e.dataTransfer?.types || []).includes("Files");
}

function mostrarSoltar() {
  const camada = $("#soltar-aqui");
  if (!camada.hidden) return;  // o dragover chega muitas vezes por segundo
  const legenda = estado.aba === "legenda";
  $(".soltar-caixa svg").outerHTML = legenda ? ICONES.legendar : ICONES.audio;
  if (legenda) {
    $("#soltar-titulo").textContent = "Solte para gerar as legendas";
    $("#soltar-formato").textContent = "Cada vídeo ganha um .srt ao lado dele";
  } else {
    const formato = $("#formato-audio").value.toUpperCase();
    $("#soltar-titulo").textContent = "Solte para converter em áudio";
    $("#soltar-formato").textContent = `Cada vídeo vira um ${formato}`;
  }
  camada.hidden = false;
}

function esconderSoltar() {
  $("#soltar-aqui").hidden = true;
}

// chamada pelo Python depois que arquivos são soltos na janela
window.aoAdicionarConversoes = (quantidade, formato) => {
  if (quantidade) {
    mostrarAba("computador");
    avisarConversoes(quantidade, formato);
  } else {
    mostrarAviso("Não encontrei nenhum vídeo no que foi arrastado.");
  }
  acompanhar();
};

// a mesma coisa, quando os arquivos são soltos com a aba de legendas aberta
window.aoAdicionarLegendas = (quantidade) => {
  if (quantidade) {
    avisarLegendas(quantidade);
  } else {
    mostrarAviso("Não encontrei nenhum vídeo no que foi arrastado.");
  }
  acompanhar();
};


// ─── Lista de downloads ────────────────────────────────────────────────────────────

let consultando = false;
let consultarDeNovo = false;
let proximaConsulta = null;

/** Pergunta ao Python como estão os downloads (rápido enquanto há algo baixando). */
async function acompanhar() {
  if (consultando) {
    consultarDeNovo = true;
    return;
  }
  consultando = true;
  clearTimeout(proximaConsulta);

  try {
    const resposta = await api().estado(estado.versao);
    if (resposta.tarefas) desenharLista(resposta.tarefas);
    estado.versao = resposta.versao;
  } catch (erro) {
    console.error(erro);
  } finally {
    consultando = false;
    const espera = consultarDeNovo ? 0 : estado.ativos ? 300 : 1000;
    consultarDeNovo = false;
    proximaConsulta = setTimeout(acompanhar, espera);
  }
}

function desenharLista(tarefas) {
  const lista = $("#tarefas");
  const presentes = new Set();

  // o mais novo fica em cima
  tarefas.slice().reverse().forEach((tarefa, posicao) => {
    presentes.add(tarefa.id);
    let elemento = estado.elementos.get(tarefa.id);
    if (!elemento) {
      elemento = criarTarefa(tarefa);
      estado.elementos.set(tarefa.id, elemento);
    }
    desenharTarefa(elemento, tarefa);
    if (lista.children[posicao] !== elemento) {
      lista.insertBefore(elemento, lista.children[posicao] || null);
    }
  });

  for (const [id, elemento] of estado.elementos) {
    if (!presentes.has(id)) {
      elemento.remove();
      estado.elementos.delete(id);
    }
  }

  estado.ativos = tarefas.some((t) => ATIVOS.has(t.estado));
  $("#limpar").hidden = !tarefas.some((t) => !ATIVOS.has(t.estado));
  $("#vazio").hidden = tarefas.length > 0;
  $("#contador").textContent = tarefas.length ? String(tarefas.length) : "";
}

function criarTarefa(tarefa) {
  const item = document.createElement("li");
  item.className = "tarefa";
  item.dataset.id = tarefa.id;
  item.innerHTML = `
    <div class="miniatura">
      ${ICONES[tarefa.tipo] || ICONES.video}
      <img alt="" draggable="false" hidden>
      <span class="selo" hidden></span>
    </div>
    <div class="corpo">
      <div class="titulo"></div>
      <div class="subtitulo"></div>
      <div class="barra" hidden><span></span></div>
      <div class="status"></div>
      <div class="detalhe-erro" hidden></div>
      <div class="avisos" hidden></div>
    </div>
    <div class="acoes"></div>`;

  // a miniatura só aparece se carregar (alguns sites não deixam)
  const imagem = item.querySelector("img");
  imagem.addEventListener("load", () => { imagem.hidden = false; });
  imagem.addEventListener("error", () => { imagem.hidden = true; });
  return item;
}

function desenharTarefa(elemento, t) {
  // nada mudou neste download: não mexe (evita piscar)
  const chave = JSON.stringify(t);
  if (elemento.dataset.chave === chave) return;
  elemento.dataset.chave = chave;
  elemento.dataset.estado = t.estado;

  // miniatura ("local" = quadro do vídeo do computador, pedido uma vez só)
  const imagem = elemento.querySelector("img");
  if (t.miniatura && imagem.dataset.endereco !== t.miniatura) {
    imagem.dataset.endereco = t.miniatura;
    if (t.miniatura === "local") {
      api().miniatura(t.id).then((endereco) => {
        if (endereco) imagem.src = endereco;
      });
    } else {
      imagem.src = t.miniatura;
    }
  }
  const selo = elemento.querySelector(".selo");
  selo.hidden = t.tipo === "video";
  selo.textContent = t.formato.toUpperCase();

  // título: o da playlist, o do vídeo ou, enquanto não se sabe, o link
  // (no vídeo do computador, parar o mouse em cima mostra onde ele está)
  const titulo = t.playlist || t.titulo || t.url;
  elemento.querySelector(".titulo").textContent = titulo;
  const local = t.tipo === "converter" || t.tipo === "legendar";
  elemento.querySelector(".titulo").title = local ? t.url : titulo;

  let subtitulo = `${t.site} · ${t.resumo}`;
  if (t.total_itens && ATIVOS.has(t.estado)) {
    subtitulo = `Vídeo ${t.item} de ${t.total_itens}`;
    if (t.titulo) subtitulo += ` · ${t.titulo}`;
  }
  elemento.querySelector(".subtitulo").textContent = subtitulo;
  elemento.querySelector(".subtitulo").title = subtitulo;

  desenharBarra(elemento.querySelector(".barra"), t);
  desenharStatus(elemento.querySelector(".status"), t);

  // erro em inglês, como veio do site (a dica em português vai no status)
  const detalheErro = elemento.querySelector(".detalhe-erro");
  detalheErro.hidden = !(t.estado === "erro" && t.dica && t.erro);
  detalheErro.textContent = t.erro;
  detalheErro.title = t.erro;

  const avisos = elemento.querySelector(".avisos");
  avisos.hidden = !t.avisos.length || t.estado === "erro";
  avisos.textContent = t.avisos.map((a) => "Aviso: " + maiuscula(a)).join(" ");
  avisos.title = avisos.textContent;

  desenharAcoes(elemento.querySelector(".acoes"), t);
}

function desenharBarra(barra, t) {
  const indefinida = t.estado === "comecando" ||
                     (COM_PORCENTAGEM.has(t.estado) && t.progresso == null);
  barra.hidden = !ATIVOS.has(t.estado) || t.estado === "fila";
  barra.classList.toggle("indefinida", indefinida);
  barra.classList.toggle("processando", t.estado === "processando");

  const preenchido = barra.firstElementChild;
  if (COM_PORCENTAGEM.has(t.estado) && t.progresso != null) {
    preenchido.style.width = `${(t.progresso * 100).toFixed(1)}%`;
  } else {
    preenchido.style.width = "";
  }
}

function desenharStatus(status, t) {
  let icone = "";
  let texto = "";

  if (t.cancelando) {
    texto = "Cancelando...";
  } else if (t.estado === "fila") {
    texto = "Na fila";
  } else if (t.estado === "comecando") {
    texto = "Preparando...";
  } else if (t.estado === "baixando") {
    texto = t.progresso != null ? `${Math.floor(t.progresso * 100)}%` : "Baixando";
    if (t.detalhe) texto += ` · ${t.detalhe}`;
  } else if (t.estado === "convertendo") {
    // o detalhe já diz o que está acontecendo ("Convertendo aac para MP3")
    texto = t.detalhe || "Convertendo";
    if (t.progresso != null) texto = `${Math.floor(t.progresso * 100)}% · ${texto}`;
  } else if (t.estado === "processando") {
    texto = t.detalhe || "Finalizando...";
  } else if (t.estado === "concluido") {
    icone = "ok";
    texto = textoConcluido(t);
  } else if (t.estado === "erro") {
    icone = "erro";
    texto = t.dica || t.erro;
  } else if (t.estado === "cancelado") {
    texto = "Cancelado";
  }

  status.innerHTML = icone ? ICONES[icone] : "";
  status.append(texto);
}

function textoConcluido(t) {
  // na legenda, o detalhe diz o idioma da fala ("português (98%)")
  if (t.tipo === "legendar") {
    const feito = t.arquivos > 1 ? "legenda embutida no vídeo" : t.arquivo;
    return `Pronto · ${feito}` + (t.detalhe ? ` · ${t.detalhe}` : "");
  }
  if (t.arquivos > 1 || t.total_itens) {
    let texto = t.arquivos === 1 ? "1 arquivo salvo" : `${t.arquivos} arquivos salvos`;
    if (t.ja_existiam === 1) texto += " (1 já estava baixado)";
    if (t.ja_existiam > 1) texto += ` (${t.ja_existiam} já estavam baixados)`;
    if (t.erros) texto += ` · ${t.erros} com erro`;
    return texto;
  }
  // o arquivo pode ganhar um "(2)" no nome, se já houver outro igual na pasta
  if (t.tipo === "converter") return `Pronto · ${t.arquivo}`;
  const numerado = / \(\d+\)\.\w+$/.test(t.arquivo);
  const texto = t.ja_existiam ? "Já estava baixado" : "Pronto";
  return numerado ? `${texto} · ${t.arquivo}` : texto;
}

function desenharAcoes(acoes, t) {
  // os botões só mudam quando muda a situação (senão o clique pode se perder)
  const chave = `${t.estado}${t.cancelando ? "-cancelando" : ""}${t.arquivos}`;
  if (acoes.dataset.chave === chave) return;
  acoes.dataset.chave = chave;

  const botoes = [];
  if (ATIVOS.has(t.estado)) {
    const cancelar = botao("cancelar", "cancelar", "", "Cancelar");
    cancelar.disabled = t.cancelando;
    botoes.push(cancelar);
  } else if (t.estado === "concluido") {
    const varios = t.arquivos > 1 || t.total_itens;
    botoes.push(
      botao("abrir", varios ? "pasta" : "abrir", varios ? "Abrir pasta" : "Abrir"),
      botao("pasta", "pasta", "", "Mostrar na pasta"),
      botao("remover", "cancelar", "", "Tirar da lista (o arquivo continua na pasta)"),
    );
  } else {
    botoes.push(
      botao("denovo", "denovo", "Tentar de novo"),
      botao("remover", "cancelar", "", "Tirar da lista"),
    );
  }
  acoes.replaceChildren(...botoes);
}

function botao(acao, icone, texto, dica = "") {
  const elemento = document.createElement("button");
  elemento.dataset.acao = acao;
  elemento.title = dica || texto;
  elemento.className = texto ? "botao-secundario" : "botao-icone";
  elemento.innerHTML = ICONES[icone];
  if (texto) elemento.append(texto);
  return elemento;
}

async function aoClicarNaTarefa(e) {
  const botaoClicado = e.target.closest("button[data-acao]");
  if (!botaoClicado) return;

  const id = Number(botaoClicado.closest(".tarefa").dataset.id);
  const metodos = {
    cancelar: "cancelar",
    remover: "remover",
    denovo: "tentar_de_novo",
    abrir: "abrir",
    pasta: "mostrar_na_pasta",
  };
  await api()[metodos[botaoClicado.dataset.acao]](id);
  acompanhar();
}


// ─── Configurações ─────────────────────────────────────────────────────────────────

function preencherNavegadores(navegadores, escolhido) {
  const opcoes = [new Option("Não usar", "")];
  for (const [valor, nome] of Object.entries(navegadores)) {
    opcoes.push(new Option(nome, valor));
  }
  $("#navegador").replaceChildren(...opcoes);
  $("#navegador").value = escolhido;
}

async function trocarPasta() {
  const resposta = await api().escolher_pasta();
  $("#pasta").textContent = resposta.pasta;
  $("#pasta").title = resposta.pasta;
}


// ─── Versões e atualização do yt-dlp ───────────────────────────────────────────────

async function carregarVersoes(versaoDoApp) {
  let texto = `Baixador ${versaoDoApp}`;
  try {
    const versoes = await api().versoes();
    texto += ` · yt-dlp ${versoes.yt_dlp}`;
  } catch (erro) {
    console.error(erro);
  }
  $("#versoes").textContent = texto;
  $("#sobre").textContent = texto;
}

async function verificarAtualizacao() {
  try {
    const resposta = await api().buscar_atualizacao();
    if (!resposta.nova) return;
    $("#texto-atualizacao").textContent =
      `Tem versão nova do yt-dlp (${resposta.nova}). ` +
      "Atualizar ajuda quando algum site para de funcionar.";
    $("#faixa-atualizacao").hidden = false;
  } catch (erro) {
    console.error(erro);
  }
}

async function atualizar() {
  const botoes = [$("#atualizar"), $("#atualizar-agora")];
  for (const b of botoes) b.disabled = true;
  $("#atualizar").textContent = "Atualizando...";
  mostrarAviso("Atualizando o yt-dlp... leva alguns segundos.", null, 0);

  try {
    const resposta = await api().atualizar();
    if (resposta.erro) {
      mostrarAviso(resposta.erro, null, 8000);
    } else if (resposta.mudou) {
      $("#faixa-atualizacao").hidden = true;
      mostrarAviso(
        `Pronto! A versão ${resposta.versao} vale quando o Baixador abrir de novo.`,
        { texto: "Reabrir agora", acao: reabrir },
        0,
      );
    } else {
      $("#faixa-atualizacao").hidden = true;
      mostrarAviso(`Você já tem a versão mais nova (${resposta.versao}).`);
    }
  } finally {
    for (const b of botoes) b.disabled = false;
    $("#atualizar").textContent = "Atualizar";
  }
}

function reabrir() {
  if (estado.ativos) {
    mostrarAviso("Espere os downloads terminarem e clique em Reabrir de novo.",
                 { texto: "Reabrir", acao: reabrir }, 0);
    return;
  }
  api().reabrir();
}


// ─── Avisos rápidos e confirmação de saída ─────────────────────────────────────────

let temporizadorDoAviso = null;

function mostrarAviso(texto, acao = null, duracao = 5000) {
  $("#texto-aviso").textContent = texto;

  const botaoDoAviso = $("#acao-aviso");
  botaoDoAviso.hidden = !acao;
  if (acao) {
    botaoDoAviso.textContent = acao.texto;
    botaoDoAviso.onclick = () => {
      $("#aviso").hidden = true;
      acao.acao();
    };
  }

  $("#aviso").hidden = false;
  clearTimeout(temporizadorDoAviso);
  if (duracao) {
    temporizadorDoAviso = setTimeout(() => { $("#aviso").hidden = true; }, duracao);
  }
}

// chamada pelo Python quando clicam no X com download em andamento
window.confirmarSaida = () => {
  const dialogo = $("#confirmar-saida");
  if (!dialogo.open) dialogo.showModal();
};
