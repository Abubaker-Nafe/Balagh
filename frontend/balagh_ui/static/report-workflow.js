// Show the form corresponding to the selected workflow action; each action retains its own required fields.
const workflow = document.querySelector("[data-report-workflow]");
const picker = workflow.querySelector("[data-workflow-picker]");
const select = picker.querySelector("select");
const forms = workflow.querySelectorAll("[data-workflow-action]");

function showSelectedAction() {
  for (const form of forms) {
    form.hidden = form.dataset.workflowAction !== select.value;
  }
}

select.addEventListener("change", showSelectedAction);
showSelectedAction();
picker.hidden = false;
