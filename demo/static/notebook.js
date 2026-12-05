const sample = document.querySelector("#sample");
const field = document.querySelector("#new-note");

function validateDraft() {
  sample.disabled = Boolean(field.value.trim());
  field.setCustomValidity(
    /[\r\n]/.test(field.value.trim()) ? "Notu tek satır olarak yaz." : "",
  );
}

sample.addEventListener("click", () => {
  field.value = sample.dataset.text;
  validateDraft();
  field.focus();
});
field.addEventListener("input", validateDraft);
validateDraft();
