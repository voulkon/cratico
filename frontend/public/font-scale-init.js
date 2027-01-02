(function () {
  var s = localStorage.getItem('app-font-scale');
  if (s) document.documentElement.style.setProperty('--font-scale', parseFloat(s));
})();
