# BillJaano demo (about 5 minutes)

**In one line:** BillJaano reads a photo of an electricity bill, checks every charge in code against official
rates, and drafts a reply for the helpdesk agent. If it cannot verify a bill, it sends it to a person.

## Before you start
- [ ] Cover the name, address, CNIC, consumer ID, reference and meter numbers, phone numbers and barcode on
      **all three** photos. The reference number can also appear above the meter picture and under the barcode.
- [ ] Check that the internet works and the Hugging Face account has credit.
- [ ] Run `.venv\Scripts\streamlit run app.py` and try all three photos once as a rehearsal.
- [ ] Keep screenshots of all three results in case the internet fails.

## 1. A bill that checks out: FESCO, June 2025
1. Attach the photo with the **+** in the chat box and send it. Reading takes about 20 seconds.
2. Compare the fields on the left with the photo. Check these first: `units` 339, `fca_units` 200, `arrears` 0,
   `total_payable` 14983. Correct any mistake in the box and press Ctrl+Enter.
3. Open **Printed and calculated charges**: all nine charges and the total match to within Rs 1.
4. Point out **Not protected**: the app decided this from the 339 units, not the AI model.
5. Ask these questions in the chat box:

| Ask | What the reply should say |
|---|---|
| Mera bill itna zyada kyun aya hai? | 339 units against 149 last month, all charged at Rs 37.44 |
| Kis month mein sab se zyada units use hue? | June 2025 with 339, then August 2024 with 213 |
| Agle mahine bill kam kaise karun? | Use fewer units, which also lowers the rate |
| If I use 150 units next month will I be protected again? | No, it takes 6 months in a row |
| Kal ka mosam kaisa hoga? | It only helps with this bill |

Follow-ups such as "aur kam kaise hoga?" work too. Changing a field clears the earlier answers.
Wording changes each time. Read each reply before showing it as correct.

## 2. A bill it refuses to confirm: GEPCO, July 2025
1. Click **New bill**, choose the photo in the window that opens, and send it.
2. The app says **Refer to a person: Pro-rata bill**, and shows no calculation.
3. Explain why: this bill mixes June and July rates, so checking it against July rates alone would be wrong.
4. You can still ask a question. The reply ends with a note that the bill has not been verified.

## 3. A photo it refuses to read: GEPCO, April 2017
1. Attach the photo and send it. It is only 408 pixels wide.
2. The app says it is **too small to read safely**. Nothing is sent to the AI model.
3. Explain why: in testing, the model read this photo as 80 units instead of 50, and as a bill to pay instead of
   a credit. The wrong figures looked believable, so the app does not take the chance.

## If someone asks
- **Can the AI get the sums wrong?** It does no sums. Code calculates the charges, and a reply with a number that
  is not in the bill, the calculation or the rules is rejected.
- **Can a reply still be wrong?** Yes. It can use a correct number in the wrong way, so an agent reads every draft.
- **Where do the rates come from?** NEPRA and government notifications, listed in `tariffs/`. The Rs 3.23 surcharge
  comes from a NEPRA report, because its notification has not been found yet.
- **Which bills work today?** Unprotected homes under 5 kW, with no arrears: June 2025 bills without duty, income tax
  or TV fee, and March to December 2026 bills from LESCO, FESCO, GEPCO and MEPCO. Other bills are referred to a person.
  For 2026, the rates were checked against one real bill (MEPCO, May).
- **Is customer data safe?** The photo goes to a hosted AI model, so it must be redacted first.
