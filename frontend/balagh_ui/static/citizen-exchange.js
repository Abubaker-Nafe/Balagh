// Exchange the single-use fragment token for an authenticated citizen session, then redirect to personal reports.
const token = new URLSearchParams(location.hash.slice(1)).get("token");
const status = document.querySelector("#exchange-status");

if (token) {
  // Remove the token from browser history before making the server-side exchange.
  history.replaceState(null, "", location.pathname);
  status.textContent = "جارٍ تسجيل الدخول…";
  try {
    const response = await fetch("/api/v1/auth/website-exchange", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token }),
    });
    if (response.ok) {
      location.replace("/citizen/reports");
    } else {
      status.textContent = "انتهت صلاحية الرابط أو استُخدم. اطلب رابطاً جديداً من تيليجرام.";
    }
  } catch {
    status.textContent = "تعذّر الاتصال بالموقع. اطلب رابطاً جديداً من تيليجرام.";
  }
}
