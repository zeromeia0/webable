/** Tailwind v3 config. Build with `make css` (see scripts/build-css.sh). */
module.exports = {
  // Every place a class name can appear: templates, the JS that builds HTML, and Python that
  // returns class names (badge/tone helpers).
  content: ["./app/templates/**/*.html", "./app/static/js/**/*.js", "./app/**/*.py"],
  theme: { extend: {} },
  plugins: [],
};
