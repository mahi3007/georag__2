Offline vector retrieval model: sentence-transformers/all-MiniLM-L6-v2
Source: https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2
Included files model/model.onnx (onnx/model_quint8_avx2.onnx from model repository)
and model/tokenizer.json, plus original model card and Apache 2.0 license.
Embedding dimension 384. Masked mean pooling, L2 normalization, FAISS IndexFlatIP.
The quantized ONNX model is included for offline CPU retrieval.
This is a text embedding model, NOT a generative language model.
No API key is required for retrieval. Use scripts/query_georag.py --format prompt
to create source-grounded context for any chosen LLM; generation is not included.
The SQLite database supports FTS5 keyword searches alongside FAISS similarity.
Use slice/document metadata to open and inspect each original PDF page.
