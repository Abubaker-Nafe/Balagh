// Submit the server-prepared, CSRF-protected Head queue entry form so eligible reports start review.
const entry = document.getElementById("head-queue-entry");
if (entry) entry.requestSubmit();
