import { MongoClient, type Db } from "mongodb";

// One client per server process. In development the module reloads on every edit, so the client
// is parked on globalThis to avoid opening a new connection each time.
const store = globalThis as unknown as { __meridianMongo?: Promise<MongoClient> };

export async function getDb(): Promise<Db> {
  const uri = process.env.MONGODB_URI;
  if (!uri) throw new Error("MONGODB_URI is not set. Add it to web/.env.local.");
  if (!store.__meridianMongo) {
    store.__meridianMongo = new MongoClient(uri, { serverSelectionTimeoutMS: 5000 })
      .connect()
      .catch((error) => {
        store.__meridianMongo = undefined; // let the next request try again
        throw error;
      });
  }
  const client = await store.__meridianMongo;
  return client.db(process.env.MONGODB_DB || "meridian");
}
