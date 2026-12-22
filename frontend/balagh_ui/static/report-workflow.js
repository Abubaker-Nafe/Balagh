// Show the form corresponding to the selected workflow action; each action retains its own required fields.
const workflow = document.querySelector("[data-report-workflow]");
const picker = workflow.querySelector("[data-workflow-picker]");
const forms = workflow.querySelectorAll("[data-workflow-action]");
let submitting = false;

if (picker) {
  const select = picker.querySelector("select");
  function showSelectedAction() {
    for (const form of forms) {
      form.hidden = form.dataset.workflowAction !== select.value;
    }
  }
  select.addEventListener("change", showSelectedAction);
  showSelectedAction();
  picker.hidden = false;
}

// Lock submission controls while the browser navigates. Keep form values enabled.
workflow.addEventListener("submit", event => {
  if (submitting) {
    event.preventDefault();
    return;
  }
  submitting = true;
  workflow.setAttribute("aria-busy", "true");
  for (const button of workflow.querySelectorAll('button[type="submit"]')) {
    button.disabled = true;
  }
  if (picker) picker.querySelector("select").disabled = true;
  if (event.submitter) event.submitter.textContent = "Saving…";
});

// Back navigation may restore an old form with an obsolete report version.
window.addEventListener("pageshow", event => {
  if (event.persisted) location.reload();
});
