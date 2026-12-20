"use client";

import { getApp, getApps, initializeApp } from "firebase/app";
import {
  GoogleAuthProvider,
  getAuth,
  signInWithPopup,
  signOut as firebaseSignOut,
  type User,
} from "firebase/auth";
import {
  addDoc,
  collection,
  doc,
  getDoc,
  getDocs,
  getFirestore,
  query,
  setDoc,
  where,
} from "firebase/firestore";
import firebaseConfig from "../../firebase-applet-config.json";
import type { FlowReconciliationItem } from "@/types/radar";

const app = getApps().length > 0 ? getApp() : initializeApp(firebaseConfig);
export const db = getFirestore(app, firebaseConfig.firestoreDatabaseId);
export const auth = getAuth(app);

export enum OperationType {
  CREATE = "create",
  UPDATE = "update",
  DELETE = "delete",
  LIST = "list",
  GET = "get",
  WRITE = "write",
}

export interface FirestoreErrorInfo {
  error: string;
  operationType: OperationType;
  path: string | null;
  authInfo: {
    userId?: string | null;
    email?: string | null;
    emailVerified?: boolean | null;
    isAnonymous?: boolean | null;
    tenantId?: string | null;
    providerInfo?: { providerId?: string | null; email?: string | null }[];
  };
}

export function handleFirestoreError(
  error: unknown,
  operationType: OperationType,
  path: string | null
): never {
  const u = auth.currentUser;
  const errInfo: FirestoreErrorInfo = {
    error: error instanceof Error ? error.message : String(error),
    operationType,
    path,
    authInfo: {
      userId: u?.uid,
      email: u?.email,
      emailVerified: u?.emailVerified,
      isAnonymous: u?.isAnonymous,
      tenantId: u?.tenantId,
      providerInfo:
        u?.providerData?.map((p) => ({ providerId: p.providerId, email: p.email })) || [],
    },
  };
  console.error("Firestore Error: ", JSON.stringify(errInfo));
  throw new Error(JSON.stringify(errInfo));
}

export async function signInWithGoogle(): Promise<User | null> {
  if (typeof window !== "undefined") {
    const standaloneUrl = new URL(window.location.href);
    if (standaloneUrl.hostname === "127.0.0.1") {
      standaloneUrl.hostname = "localhost";
      window.location.replace(standaloneUrl.toString());
      return null;
    }
  }
  const provider = new GoogleAuthProvider();
  const cred = await signInWithPopup(auth, provider);
  return cred.user;
}

export async function signOutUser(): Promise<void> {
  await firebaseSignOut(auth);
}

export interface PersistedFlowOverride {
  ownerId: string;
  ticker: string;
  flow_score: number;
  flow_20d_status: "POSITIVE" | "NEUTRAL" | "NEGATIVE";
  fundamental_score?: number;
  note: string;
  source_url?: string;
  updatedAt: string;
}

export async function saveFlowOverrideToFirestore(
  uid: string,
  payload: Omit<PersistedFlowOverride, "ownerId" | "updatedAt">
): Promise<void> {
  const cleanTicker = payload.ticker.toUpperCase().replace(/[^A-Z0-9._-]/g, "");
  const docId = `${uid}_${cleanTicker}`;
  const path = `flow_overrides/${docId}`;
  const docData: Record<string, unknown> = {
    ownerId: uid,
    ticker: cleanTicker,
    flow_score: payload.flow_score,
    flow_20d_status: payload.flow_20d_status,
    note: payload.note.slice(0, 500),
    updatedAt: new Date().toISOString(),
  };
  if (payload.fundamental_score != null) {
    docData.fundamental_score = payload.fundamental_score;
  }
  if (payload.source_url) {
    docData.source_url = payload.source_url.slice(0, 512);
  }
  try {
    await setDoc(doc(db, "flow_overrides", docId), docData);
  } catch (err) {
    handleFirestoreError(err, OperationType.WRITE, path);
  }
}

export async function loadFlowOverridesFromFirestore(
  uid: string
): Promise<PersistedFlowOverride[]> {
  const path = "flow_overrides";
  try {
    const q = query(collection(db, path), where("ownerId", "==", uid));
    const snap = await getDocs(q);
    return snap.docs.map((d) => d.data() as PersistedFlowOverride);
  } catch (err) {
    handleFirestoreError(err, OperationType.LIST, path);
  }
}

export async function saveFundFlowToFirestore(
  uid: string,
  payload: Omit<FlowReconciliationItem, "source_url">
): Promise<void> {
  const path = "fund_flows";
  const docData: Record<string, unknown> = {
    ownerId: uid,
    provider: payload.provider.slice(0, 80),
    asset_class: payload.asset_class.slice(0, 120),
    period: payload.period.slice(0, 60),
    dimension: payload.dimension,
    net_flow_usd_b: payload.net_flow_usd_b,
    universe_note: payload.universe_note.slice(0, 300),
    interpretation: payload.interpretation.slice(0, 300),
    confidence: payload.confidence,
    updatedAt: new Date().toISOString(),
  };
  if (payload.stock_usd_t != null) {
    docData.stock_usd_t = payload.stock_usd_t;
  }
  try {
    await addDoc(collection(db, path), docData);
  } catch (err) {
    handleFirestoreError(err, OperationType.CREATE, path);
  }
}

export async function loadFundFlowsFromFirestore(
  uid: string
): Promise<FlowReconciliationItem[]> {
  const path = "fund_flows";
  try {
    const q = query(collection(db, path), where("ownerId", "==", uid));
    const snap = await getDocs(q);
    return snap.docs.map((d) => d.data() as FlowReconciliationItem);
  } catch (err) {
    handleFirestoreError(err, OperationType.LIST, path);
  }
}

export async function saveChecklistToFirestore(
  uid: string,
  checkedIds: string[]
): Promise<void> {
  const path = `checklists/${uid}`;
  try {
    await setDoc(doc(db, "checklists", uid), {
      ownerId: uid,
      checkedIds: checkedIds.slice(0, 20),
      updatedAt: new Date().toISOString(),
    });
  } catch (err) {
    handleFirestoreError(err, OperationType.WRITE, path);
  }
}

export async function loadChecklistFromFirestore(uid: string): Promise<string[] | null> {
  const path = `checklists/${uid}`;
  try {
    const snap = await getDoc(doc(db, "checklists", uid));
    if (!snap.exists()) return null;
    const data = snap.data();
    return Array.isArray(data.checkedIds) ? (data.checkedIds as string[]) : [];
  } catch (err) {
    handleFirestoreError(err, OperationType.GET, path);
  }
}
