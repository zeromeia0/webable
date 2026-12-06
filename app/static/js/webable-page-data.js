/*
 * Server values for page scripts. Templates render them into
 *   <script type="application/json" id="wb-data-…">{…}</script>
 * and scripts in static/js/pages/ read them with wbData("wb-data-…").key.
 */
(function () {
  var cache = {};
  window.wbData = function (id) {
    if (!(id in cache)) {
      var el = document.getElementById(id);
      cache[id] = el ? JSON.parse(el.textContent || "{}") : {};
    }
    return cache[id];
  };
})();
