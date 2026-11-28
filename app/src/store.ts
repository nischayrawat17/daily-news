// IndexedDB: everything personal stays on the phone.
//   seen_lessons  {id, at}                     lessons never shown in the feed again
//   saved         {key, kind, id, title, ...}  news items + lessons
//   quiz_results  {key, id, at, correct, total}
//   fsrs_cards    {id, card, ...}              ts-fsrs review state per lesson
//   prefs         {key, value}                 small settings (e.g. queued key terms)

const DB_NAME = "daily-news";
const DB_VERSION = 1;
export type StoreName = "seen_lessons" | "saved" | "quiz_results" | "fsrs_cards" | "prefs";
const KEYS: Record<StoreName, string> = {
  seen_lessons: "id",
  saved: "key",
  quiz_results: "key",
  fsrs_cards: "id",
  prefs: "key",
};

let dbp: Promise<IDBDatabase> | null = null;

function open(): Promise<IDBDatabase> {
  dbp ??= new Promise((resolve, reject) => {
    const req = indexedDB.open(DB_NAME, DB_VERSION);
    req.onupgradeneeded = () => {
      const db = req.result;
      for (const [name, keyPath] of Object.entries(KEYS)) {
        if (!db.objectStoreNames.contains(name)) db.createObjectStore(name, { keyPath });
      }
    };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
  return dbp;
}

function wrap<T>(req: IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

async function os(name: StoreName, mode: IDBTransactionMode): Promise<IDBObjectStore> {
  return (await open()).transaction(name, mode).objectStore(name);
}

export async function get<T>(name: StoreName, key: string): Promise<T | undefined> {
  return wrap((await os(name, "readonly")).get(key)) as Promise<T | undefined>;
}

export async function put<T extends object>(name: StoreName, value: T): Promise<void> {
  await wrap((await os(name, "readwrite")).put(value));
}

export async function del(name: StoreName, key: string): Promise<void> {
  await wrap((await os(name, "readwrite")).delete(key));
}

export async function all<T>(name: StoreName): Promise<T[]> {
  return wrap((await os(name, "readonly")).getAll()) as Promise<T[]>;
}

export async function keys(name: StoreName): Promise<Set<string>> {
  const k = await wrap((await os(name, "readonly")).getAllKeys());
  return new Set(k.map(String));
}

// ---------- prefs helpers ----------
export async function getPref<T>(key: string, fallback: T): Promise<T> {
  const row = await get<{ key: string; value: T }>("prefs", key);
  return row ? row.value : fallback;
}

export async function setPref<T>(key: string, value: T): Promise<void> {
  await put("prefs", { key, value });
}

// Ask the browser not to evict our data (iOS honours this for installed PWAs).
export async function persist(): Promise<void> {
  try {
    if (navigator.storage?.persist && !(await navigator.storage.persisted())) await navigator.storage.persist();
  } catch {
    /* not critical */
  }
}
