/**
 * Display text case.
 *
 * Much of the master data (people, customers, sites) was keyed in ALL CAPS,
 * so screens showed "SATYAJIT TUNG" next to "Parsuram Samal". To keep the whole
 * app consistent, any text on screen written in all capitals (dropdowns,
 * tables, lists, dialogs, cards ...) is shown in Title Case ("Satyajit Tung").
 * Text that already has small letters is left as typed, and so are codes (anything with digits or
 * symbols, such as BHADRAK/SC/00014) and known short forms (GST, HQ, BYD ...).
 *
 * Only the display changes: form values and stored data are untouched.
 * Add the keep-case class to an element whose text must show as stored.
 */

/** Short forms that stay in capitals even inside an all-caps text. */
const KEEP_UPPER = new Set([
  'AC', 'AGM', 'AMC', 'API', 'ATM', 'BOM', 'BYD', 'CEO', 'CFO', 'CGST', 'CIN',
  'COO', 'CRM', 'CSV', 'CTC', 'CTO', 'DA', 'DC', 'DGM', 'DOB', 'DOJ', 'EMI',
  'EOD', 'EPF', 'ERP', 'ESI', 'ESIC', 'ESOP', 'EWB', 'FIR', 'FY', 'GB', 'GM',
  'GPS', 'GRN', 'GST', 'GSTIN', 'GSTR', 'HDFC', 'HO', 'HQ', 'HR', 'HRA', 'HSN',
  'HSRP', 'ICICI', 'ID', 'IDBI', 'IFSC', 'IGST', 'II', 'III', 'IMPS', 'INR', 'IRN',
  'IT', 'ITC', 'IV', 'JCB', 'JPEG', 'JPG', 'JR', 'JV', 'KG', 'KM', 'KYC',
  'LLC', 'LLP', 'LTA', 'LTR', 'LWF', 'MB', 'MD', 'MRP', 'MSME', 'NA', 'NEFT',
  'NOC', 'NOS', 'NPCI', 'NPS', 'OEM', 'OK', 'OT', 'OTP', 'PAN', 'PCS', 'PDF',
  'PF', 'PNG', 'PO', 'POS', 'PSU', 'PT', 'QR', 'QTY', 'RC', 'RO', 'RTGS',
  'SAC', 'SBI', 'SGST', 'SKU', 'SLA', 'SMS', 'SOP', 'SOS', 'SR', 'TA', 'TCS',
  'TDS', 'TIN', 'TTPL', 'UAN', 'UK', 'UOM', 'UPI', 'URL', 'USA', 'USD', 'UTGST',
  'VI', 'VII', 'VIII', 'VIN', 'VP', 'XLS', 'XLSX',
]);

/** A word of capital letters, optionally wrapped in brackets or punctuation. */
const WORD = /^([("'[]*)([A-Z][A-Z'.&-]*)([)"'\],.:;]*)$/;

/** True when the text is written in capitals and has a word worth recasing. */
function isAllCapsText(text: string): boolean {
  if (/[a-z]/.test(text)) return false;
  return text.split(/\s+/).some((token) => {
    const m = WORD.exec(token);
    return !!m && m[2].length > 1 && !KEEP_UPPER.has(m[2].replace(/[.]/g, ''));
  });
}

/**
 * "SATYAJIT TUNG (10)" -> "Satyajit Tung (10)". Text with any small letter is
 * returned unchanged, as are codes and known short forms.
 */
export function displayTextCase(text: string): string {
  if (!text || !isAllCapsText(text)) return text;
  return text.replace(/\S+/g, (token) => {
    const m = WORD.exec(token);
    if (!m || KEEP_UPPER.has(m[2].replace(/[.]/g, ''))) return token;
    // Each run of letters gets a capital first letter: O'BRIEN -> O'Brien.
    const word = m[2].replace(/[A-Z]+/g, (run) => run[0] + run.slice(1).toLowerCase());
    return m[1] + word + m[3];
  });
}

/**
 * Never touch icon ligatures (their name is their text), editable text
 * (a textarea's text is its value), code samples, or anything a page marks
 * with the keep-case class because it must show exactly as stored.
 */
const SKIP =
  'mat-icon, .material-symbols-outlined, .material-icons, textarea, [contenteditable], script, style, code, pre, .keep-case';

function fixTextNode(node: Text): void {
  const parent = node.parentElement;
  if (!parent || parent.closest(SKIP)) return;
  const fixed = displayTextCase(node.data);
  if (fixed !== node.data) node.data = fixed;
}

function fixTree(root: Node): void {
  if (root.nodeType === Node.TEXT_NODE) {
    fixTextNode(root as Text);
    return;
  }
  if (!(root instanceof Element)) return;
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  for (let n = walker.nextNode(); n; n = walker.nextNode()) fixTextNode(n as Text);
}

let installed = false;

/**
 * Watches the page and recases all-caps text as it appears or changes. Call
 * once at start-up (it is a no-op outside a browser or when already running).
 */
export function installDisplayTextCase(): void {
  if (installed || typeof document === 'undefined' || typeof MutationObserver === 'undefined') {
    return;
  }
  installed = true;
  const observer = new MutationObserver((mutations) => {
    for (const m of mutations) {
      if (m.type === 'characterData') fixTree(m.target);
      else m.addedNodes.forEach(fixTree);
    }
  });
  observer.observe(document.body, { childList: true, characterData: true, subtree: true });
  fixTree(document.body);
}
