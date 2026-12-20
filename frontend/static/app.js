// Пример клиента из первой строки набора данных UCI.
const example = {
  PAY: [2, 2, -1, -1, -2, -2],
  BILL_AMT: [3913, 3102, 689, 0, 0, 0],
  PAY_AMT: [0, 689, 0, 0, 0, 0],
};
const payNames = ["PAY_0", "PAY_2", "PAY_3", "PAY_4", "PAY_5", "PAY_6"];
const months = ["сентябрь", "август", "июль", "июнь", "май", "апрель"];

function addInputs(containerId, names, values, min, max) {
  const container = document.getElementById(containerId);
  names.forEach((name, i) => {
    const label = document.createElement("label");
    label.textContent = months[i] + " ";
    const input = document.createElement("input");
    input.type = "number";
    input.name = name;
    input.value = values[i];
    input.required = true;
    if (min !== null) input.min = min;
    if (max !== null) input.max = max;
    label.appendChild(input);
    container.appendChild(label);
  });
}

addInputs("pay", payNames, example.PAY, -2, 10);
addInputs("bill", months.map((_, i) => "BILL_AMT" + (i + 1)), example.BILL_AMT, null, null);
addInputs("payamt", months.map((_, i) => "PAY_AMT" + (i + 1)), example.PAY_AMT, 0, null);

document.getElementById("application").addEventListener("submit", async (event) => {
  event.preventDefault();
  const payload = {};
  for (const [key, value] of new FormData(event.target).entries()) {
    payload[key] = Number(value);
  }
  const text = document.getElementById("result-text");
  document.getElementById("result").hidden = false;
  try {
    const response = await fetch("/api/predict", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const body = await response.json();
    if (!response.ok) {
      text.textContent = "Ошибка " + response.status + ": " + JSON.stringify(body.detail);
      return;
    }
    const percent = (body.probability * 100).toFixed(1);
    document.getElementById("bar-fill").style.width = percent + "%";
    text.textContent = "Вероятность дефолта: " + percent + "%. " +
      (body.prediction === 1 ? "Высокий риск." : "Низкий риск.");
    document.getElementById("result-meta").textContent =
      "Версия модели: " + body.model_version;
  } catch (error) {
    text.textContent = "API недоступно: " + error;
  }
});
