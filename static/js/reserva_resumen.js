// Resumen en vivo de la estadía en el formulario público de reserva.
// Solo lee el formulario: el total es un estimado (plan + extras) y el
// precio final se confirma por WhatsApp.
(function () {
  'use strict';

  var form = document.getElementById('reserva-form');
  if (!form) return;

  var cabanaSelect = document.getElementById('cabana_id');
  var tarifaSelect = document.getElementById('tarifa_id');
  var inicioInput  = document.getElementById('fecha_inicio');
  var finInput     = document.getElementById('fecha_fin');
  var extrasInputs = form.querySelectorAll('input[name="extras"]');

  var fotoImg     = document.getElementById('resumen-foto-img');
  var fotoVacia   = document.getElementById('resumen-foto-vacia');
  var cabanaTexto = document.getElementById('resumen-cabana');
  var entrada     = document.getElementById('resumen-entrada');
  var salida      = document.getElementById('resumen-salida');
  var noches      = document.getElementById('resumen-noches');
  var lineas      = document.getElementById('resumen-lineas');
  var lineaPlan   = document.getElementById('resumen-linea-plan');
  var planTexto   = document.getElementById('resumen-plan');
  var planPrecio  = document.getElementById('resumen-plan-precio');
  var total       = document.getElementById('resumen-total');

  var DIAS  = ['dom', 'lun', 'mar', 'mié', 'jue', 'vie', 'sáb'];
  var MESES = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic'];
  var numero = new Intl.NumberFormat('es-CO', { maximumFractionDigits: 0 });

  function pesos(valor) {
    return '$' + numero.format(valor);
  }

  // 'YYYY-MM-DD' → Date local, sin el desfase de zona horaria de new Date(string)
  function leerFecha(valor) {
    if (!valor) return null;
    var p = valor.split('-');
    return new Date(Number(p[0]), Number(p[1]) - 1, Number(p[2]));
  }

  function formatoFecha(fecha) {
    return DIAS[fecha.getDay()] + ' ' + fecha.getDate() + ' ' + MESES[fecha.getMonth()];
  }

  function actualizarCabana() {
    var opcion = cabanaSelect.options[cabanaSelect.selectedIndex];
    var elegida = opcion && opcion.value;
    var imagen = elegida ? opcion.dataset.imagen : '';

    cabanaTexto.textContent = elegida ? opcion.textContent.trim() : 'Tu estadía';

    if (imagen) {
      if (fotoImg.getAttribute('src') !== imagen) fotoImg.src = imagen;
      fotoImg.alt = opcion.textContent.trim();
      fotoImg.hidden = false;
      fotoVacia.hidden = true;
    } else {
      fotoImg.hidden = true;
      fotoImg.removeAttribute('src');
      fotoVacia.hidden = false;
      fotoVacia.textContent = elegida ? 'Esta cabaña aún no tiene foto' : 'Elige una cabaña para verla aquí';
    }
  }

  function actualizarFechas() {
    var inicio = leerFecha(inicioInput.value);
    var fin    = leerFecha(finInput.value);

    entrada.textContent = inicio ? formatoFecha(inicio) : '—';
    salida.textContent  = fin ? formatoFecha(fin) : '—';

    if (inicio && fin) {
      var n = Math.round((fin - inicio) / 86400000);
      if (n < 0)       noches.textContent = 'Revisa las fechas';
      else if (n === 0) noches.textContent = 'Mismo día';
      else              noches.textContent = n + (n === 1 ? ' noche' : ' noches');
    } else {
      noches.textContent = '';
    }

    // La salida no puede ser antes de la entrada
    finInput.min = inicioInput.value || '';
  }

  function actualizarTotal() {
    var suma = 0;

    var opcion = tarifaSelect.options[tarifaSelect.selectedIndex];
    if (opcion && opcion.value) {
      var precio = Number(opcion.dataset.precio) || 0;
      planTexto.textContent  = opcion.dataset.plan + ' · ' + opcion.dataset.temporada;
      planPrecio.textContent = pesos(precio);
      lineaPlan.hidden = false;
      suma += precio;
    } else {
      lineaPlan.hidden = true;
    }

    lineas.querySelectorAll('.resumen__linea--extra').forEach(function (fila) {
      fila.remove();
    });

    extrasInputs.forEach(function (input) {
      if (!input.checked) return;
      var precio = Number(input.dataset.precio) || 0;
      var fila = document.createElement('div');
      var dt = document.createElement('dt');
      var dd = document.createElement('dd');
      fila.className = 'resumen__linea resumen__linea--extra';
      dt.textContent = input.dataset.nombre;
      dd.textContent = pesos(precio);
      fila.appendChild(dt);
      fila.appendChild(dd);
      lineas.appendChild(fila);
      suma += precio;
    });

    total.textContent = suma > 0 ? pesos(suma) : '—';
  }

  function actualizar() {
    actualizarCabana();
    actualizarFechas();
    actualizarTotal();
  }

  form.addEventListener('change', actualizar);
  form.addEventListener('input', function (e) {
    if (e.target === inicioInput || e.target === finInput) actualizarFechas();
  });

  // El navegador puede restaurar valores al volver atrás
  actualizar();
})();
