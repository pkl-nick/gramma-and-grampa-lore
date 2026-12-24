/* Runs on the browser's audio thread and passes the microphone's samples to today.js. */
class Microphone extends AudioWorkletProcessor {
  constructor() {
    super();
    this.batch = new Float32Array(2048);
    this.filled = 0;
  }

  process(inputs) {
    const samples = inputs[0][0];
    if (samples) {
      this.batch.set(samples, this.filled);
      this.filled += samples.length;
      if (this.filled === this.batch.length) {
        this.port.postMessage(this.batch);    // a copy: the batch is used again
        this.filled = 0;
      }
    }
    return true;
  }
}

registerProcessor("microphone", Microphone);
