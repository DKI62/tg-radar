import { initialState, reducer, type Action } from "@/app/state";
import type { DataAdapter, DataRequest, DataSnapshot } from "./data";

/** Synchronous in-memory adapter for browser demo. No SQLite persistence claim. */
export class BrowserSessionAdapter implements DataAdapter {
  state = initialState();
  apply(action: Action) {
    this.state = reducer(this.state, action);
    return this.state;
  }
  async snapshot(): Promise<DataSnapshot> {
    return {
      contractVersion: 1,
      ...this.state.data,
      items: this.state.items,
      preferences: this.state.preferences,
      batch: this.state.batch,
      processedIds: this.state.processedIds,
    };
  }
  async execute(request: DataRequest) {
    if (
      request.contractVersion !== 1 ||
      request.revision !== this.state.data.revision
    )
      throw new Error("Несовместимая версия demo-состояния.");
    this.apply(request.action);
    this.state = {
      ...this.state,
      data: { ...this.state.data, revision: this.state.data.revision + 1 },
    };
    return this.snapshot();
  }
}
