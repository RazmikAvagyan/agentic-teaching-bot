# Retrieval Augmented Generation (RAG) in Large Language Models

**Audience:** 3rd-year CS students  
**Duration:** 75 min  
**Language:** English

## Summary
This lecture introduces Retrieval Augmented Generation (RAG) as a method to enhance language models with external knowledge through retrieval [Slide 2]. It highlights that neural networks store learned knowledge in parameters, while RAG retrieves relevant documents to augment model responses [Slide 4] [Slide 6]. Sparse retrieval methods like TF-IDF and BM25 are fast but limited, whereas dense retrieval using models like BERT improves relevance [Slide 13] [Slide 15] [Slide 18]. Modern retrievers use dual encoders or cross-attention and are trained with contrastive loss or inverse cloze tasks [Slide 21] [Slide 22] [Slide 23]. Key RAG systems include RAG (Lewis et al., 2020), REALM, RETRO, and RePLUG, each offering different retrieval and training strategies [Slide 36] [Slide 42] [Slide 48] [Slide 53]. The lecture also covers long-context RAG, where retrieved contexts can extend beyond model limits, and emphasizes that not all context parts are equally important [Slide 62] [Slide 63]. Advanced RAG systems support multimodal inputs and fully end-to-end training, improving reasoning and retrieval accuracy [Slide 58] [Slide 60]. The most prevalent approach remains naive RAG, though more sophisticated systems offer better performance and parameter efficiency [Slide 56] [Slide 51].

## Learning objectives
1. Understand the core concept of Retrieval Augmented Generation (RAG) and its role in improving factual accuracy in LLMs [Slide 6]
2. Compare sparse and dense retrieval methods, including their strengths and limitations [Slide 11] [Slide 16]
3. Explain how modern RAG architectures like REALM, RETRO, and RePLUG improve parameter efficiency and retrieval quality [Slide 42] [Slide 48] [Slide 51] [Slide 53]
4. Identify the challenges of long-context RAG and how retrieval-augmented contexts enhance reasoning [Slide 61] [Slide 64] [Slide 65]
5. Explore multimodal RAG systems and their applications in retrieval-augmented language modeling [Slide 58] [Slide 59]

## Concept map
- **Retrieval Augmented Generation (RAG)** [Slide 2] [Slide 6] [Slide 26] [Slide 36] [Slide 47] - Enables LLMs to access external knowledge by retrieving relevant documents, improving accuracy and factual reliability.
- **Sparse vs Dense Retrieval** [Slide 11] [Slide 13] [Slide 15] [Slide 16] - Sparse methods (e.g., TF-IDF, BM25) use keyword matching; dense methods use embeddings for semantic similarity, offering better contextual relevance.
- **Neural Retrievers with BERT and Cross-Attention** [Slide 18] [Slide 19] [Slide 21] [Slide 22] - Models like BERT and dual encoders enable semantic retrieval by learning contextual representations of queries and documents.
- **Modern RAG Architectures (REALM, RETRO, RePLUG)** [Slide 42] [Slide 48] [Slide 53] [Slide 55] - These systems improve retrieval and generation by integrating retrieval into pre-training or fine-tuning, enhancing parameter efficiency and performance.
- **Long Context in RAG** [Slide 61] [Slide 62] [Slide 63] - Allows retrieval of longer contextual information, enabling more comprehensive reasoning and better handling of complex queries.
- **Retrieval-Augmented Generation Training Objectives** [Slide 39] [Slide 40] - Defines how the model learns to generate responses conditioned on retrieved documents, improving factual consistency.
- **Parameter Efficiency in RAG Systems** [Slide 51] [Slide 52] - Systems like RETRO and RETRO++ achieve high performance with minimal parameter overhead, making them scalable and efficient.
- **Multimodal RAG (e.g., RA-CM3)** [Slide 58] [Slide 59] - Extends RAG to handle images and text jointly, enabling richer, more context-aware generation in multimodal applications.

**Prerequisites:**
- Understanding of neural networks and their parameter-based learning
- Familiarity with BERT and other pre-trained language models
- Basic knowledge of retrieval systems (sparse and dense)
- Concept of embeddings and vector spaces
- Introduction to language modeling and training objectives

## Timed lesson plan

| Time (min) | Section | Activity | Slides |
|---|---|---|---|
| 0-12 | Introduction to RAG and Neural Networks | Explain how neural networks store knowledge in parameters and why this leads to limitations in modifying facts [Slide 4] [Slide 6] *Example:* A trained model cannot easily update its knowledge without retraining [Slide 6] | 4, 6 |
| 12-24 | Sparse vs Dense Retrieval | Show how TF-IDF fails to recognize semantic similarity between 'car' and 'automobile' using BERT embeddings [Slide 18] [Slide 19]. | 13, 15, 18, 19 |
| 24-36 | Modern RAG Architectures | Compare RETRO’s chunk-level retrieval with REALM’s cross-attention and RePLUG’s black-box adaptation [Slide 42] [Slide 48] [Slide 53]. *Example:* RETRO uses chunk-level retrieval and cross-attention to integrate retrieved content [Slide 48] | 42, 48, 51, 53 |
| 36-48 | Long Context and Reasoning in RAG | Explain how multiple retrieved passages (needles) are used in reasoning steps, as shown in Slide 66 [Slide 66]. | 61, 64, 65 |
| 48-59 | Multimodal RAG and Future Directions | Introduce RA-CM3 and its role in extending RAG to vision-language tasks [Slide 58] [Slide 59] *Example:* RA-CM3 retrieves multimodal content to augment language model outputs [Slide 59] | 58, 59 |
| 59-71 | Exercise | RAG System Comparison Activity |  |
| 71-75 | Recap & Q&A | Students reflect on key concepts and answer brief questions about RAG systems and retrieval methods |  |

## Exercise
**RAG System Comparison Activity** (12 min)

In groups of 2–3, compare two RAG systems (e.g., REALM vs RETRO) using the criteria: retrieval method, parameter efficiency, training process, and reasoning support. Summarize your findings in one sentence.

## Recap
Summarize the key concepts: RAG addresses knowledge limitations in LLMs by retrieving external data; sparse methods are fast but semantically weak, while dense methods like BERT-based retrieval offer better understanding; modern systems like RETRO and RePLUG improve efficiency and reasoning through advanced retrieval and integration techniques; long context and multimodal RAG expand the model’s ability to reason and generate accurate responses [Slide 6] [Slide 11] [Slide 48] [Slide 51] [Slide 61] [Slide 58].

## Web resources
- [Web 1] Hybrid RAG: Combining Dense (Semantic) and Sparse (Keyword ... - https://andreinita.co/learning/rag-fundamentals/11-hybrid-rag-combining-dense-and-sparse-search/ - It clearly explains how hybrid RAG combines dense and sparse retrieval, which is essential for understanding modern retrieval strategies in practice.
- [Web 2] Implementing Hybrid Search for RAG: Combining Dense and ... - https://www.wickedsmartdata.com/articles/implementing-hybrid-search-for-rag-combining-dense-and-sparse-retrieval - Provides a complete implementation of hybrid search with Reciprocal Rank Fusion, offering students hands-on insight into building effective RAG systems.
- [Web 3] Embedding Models for RAG: Picking Dense, Sparse, and Hybrid ... - https://analyticsmadesimple.com/tutorials/embedding-models-for-rag-dense-sparse-hybrid/ - Helps students understand the fundamental differences between dense and sparse retrieval, a key concept for selecting appropriate retrieval methods in RAG.
- [Web 4] Retrieval-augmented generation - Wikipedia - https://en.wikipedia.org/wiki/Retrieval-augmented_generation - Gives historical context and definition of RAG, establishing the foundational concept that is critical for teaching the topic to beginners.

## Revision notes
- Section 2 lacks a clear example of dense retrieval failure in semantic similarity, despite Slide 18 and 19 showing BERT-based methods [Slide 18] [Slide 19].
- Section 3 overemphasizes RETRO without sufficient contrast to REALM or RePLUG, missing key differences in retrieval mechanisms [Slide 42] [Slide 48].
- Section 4's 'multiple needles and reasoning' example is vague and not directly supported by slide content [Slide 65] [Slide 66].
- Section 5 introduces RA-CM3 without linking it to prior RAG concepts or retrieval challenges [Slide 58] [Slide 59].
- Applied fixes: section 2: activity, section 3: activity, section 4: activity
- Timing: LLM total was 64 min; adjusted to 75 min (recap 4 min)

**Checks:**
- ✅ Minutes sum to duration (75/75 min)
- ✅ At least 1 exercise (RAG System Comparison Activity)
- ✅ 3-5 objectives (5 objectives)
- ✅ Every section cites a slide (all sections)
- ✅ At least 3 web resources (4 resources)

## Grounding
- [Slide N] = content taken from slide N of the uploaded lecture
- [Web K] = content from web resource K (verified, working URL)
