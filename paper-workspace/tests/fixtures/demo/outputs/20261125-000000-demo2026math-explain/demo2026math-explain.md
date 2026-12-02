---
type: source
kind: paper-explain
citekey: "demo2026math"
title: "[시험] 수식 렌더링 확인용 고정 노트"
pdf: "paper-workspace/tests/fixtures/demo/demo2026math.pdf"
pages: 2
agent: claude
model: "fixture"
created: "2026-11-25"
source_run: "20261125-000000-demo2026math-explain"
check: passed
status: draft
---

# [시험] 수식 렌더링 확인용 고정 노트

> [!info] 시험용 고정 노트(paper-workspace tests/fixtures/demo). paper_run이 만든 해설이 아니며 내용은 화면 확인용이다. [배경]·[해석] 태그 모양과 수식 렌더링을 본다.

## 1. 기본정보

- 이 노트는 수식·태그 렌더링을 확인하려고 만든 고정 노트이다 [해석].
- 시험 PDF 1쪽은 손실 함수를 적는다 [사실-p.1].

## 2. 연구 배경

시험 PDF는 제곱 오차 손실 $L = \sum_i (y_i - f(x_i))^2$을 최소화한다고 적는다 [사실-p.1]. 정답률(ACR)은 42.5%로 적혀 있다 [사실-p.1]. 비용 표기 "between $5 and $10"은 수식이 아니라 글자로 보여야 한다 [해석].

## 3. 이론적 배경·용어

- **소프트맥스(softmax)**: 점수 벡터 $z$를 확률로 바꾸는 함수로, $p_k = \frac{e^{z_k}}{\sum_j e^{z_j}}$이다 [사실-p.2]
- **기댓값**: 확률변수 $X$의 평균으로 $\mathbb{E}[X] = \sum_x x\,P(X=x)$로 쓴다 [배경]

## 4. 방법

### 손실과 정규화
시험 PDF의 손실은 아래 식이다 [사실-p.1].

$$
L(\theta) = \frac{1}{N}\sum_{i=1}^{N} \bigl(y_i - f_\theta(x_i)\bigr)^2 + \lambda \lVert \theta \rVert_2^2
$$

정규화 항 $\lambda \lVert \theta \rVert_2^2$는 이 시험 노트가 덧붙인 예시이다 [해석].

### 반복 실험
각 실행은 5번 반복한다 [사실-p.2]. 한 줄짜리 블록 수식도 그린다 [해석].

$$ \mathrm{ACR} = \frac{\#\,\text{성공}}{\#\,\text{시도}} $$

## 5. 결과

| 항목 | 값 | 태그 |
|---|---|---|
| 정답률 | 42.5% | [사실-p.1] |
| 반복 횟수 | 5 | [사실-p.2] |
| 신뢰구간 $\pm 1.96\,\sigma/\sqrt{n}$ | 해석용 예시 | [해석] |

## 6. 핵심 발견

소프트맥스 출력의 합은 언제나 $\sum_k p_k = 1$이다 [배경]. 이 시험 노트에는 실제 발견이 없다 [해석].

## 7. 한계

### 저자가 인정한 한계
시험 PDF에는 한계 절이 없다 [해석].

### AI가 본 한계
- 고정 노트라서 점검기(explain_check)를 거치지 않았다 [해석]

## 8. 내 연구와의 연결

- 수식이 많은 논문(예: 학습 곡선 모형)을 읽을 때 이 화면이 수식을 제대로 그리는지 미리 확인하는 용도이다 [해석]

## 나의 메모
