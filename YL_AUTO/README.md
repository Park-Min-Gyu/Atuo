> v30.1 (2026-12-31): FJ5045 물성값은 config 가 아니라 따로 둔 파일 `materials/FJ5045.json` 에서 읽음. 이 저장소에는 물성값과 부품 형상을 두지 않음. 메시와 해석은 v30.0 과 같음 - `수정내역_v30.md` 끝 참고
> v30 (2026-12-30): **`run_hex.bat` 더블클릭 한 번으로 헥사 자동화** (CAD -> 2 mm 헥사 -> INNER / OUTER / LOAD_RP -> Abaqus -> 결과). 메시 파일 `mesh/<모델>_hm.inp` 에도 세트 3 개를 자동으로 넣고 다시 읽어 확인, 요소는 C3D8RH (C3D8 로 바꿀 수 있음), 가장 나쁜 요소의 품질을 0.3 안팎에서 0.6 이상으로, 1/2·1/4 모델은 온전한 부싱으로 펼침 - `수정내역_v30.md` 참고
> v29 (2026-12-28): 자동 헥사를 새로 짬 - 단면을 반듯한 사각형으로 나누고(대칭 형상은 정확히 대칭) 모든 절점을 한꺼번에 펴서 요소 줄이 곧음, 메시가 CAD 를 빠뜨리면 알려 줌, 모델당 1~3 분. gmsh 필요 (4.14 이상 권장, `python -m pip install -U gmsh`). 예전 메시는 `remesh_hex.bat` 으로 다시 만들기 - `수정내역_v29.md` 참고
> v28.7 (2026-12-03): 오목 모서리가 없는 형상에서 자동 헥사 시도(칸 채움 0.6 등)가 빠지던 문제, 1 mm 세분이 전체 길이에 걸려 요소가 폭증하던 문제 수정 (Gearcase case02) - `수정내역_v28.md` 끝 참고
> v28.6 (2026-12-02): LHS 처럼 요소보다 얇은 단차/틈이 있는 형상도 새 방식(테두리 따라가기 + 1 mm)으로 통과 (칸 채움 기준 0.6 시도 추가), Part6 도 새 방식으로 통과 - `수정내역_v28.md` 끝 참고
> v28.5 (2026-12-01): 자동 헥사 요소 줄이 형상 테두리(링/립 테두리, 패드 윤곽, 보어 링 테두리)를 따라 돌게 함, 둥근 면(필렛) 구간은 축 방향 1 mm (`hex_grid.fine_mm`) - `수정내역_v28.md` 끝 참고
> v28.4 (2026-12-01): 자동 헥사 끝면/단면 무늬를 줄 맞춰 만듦 (단면을 gmsh 준정렬 사각형으로, 불규칙 절점 13 % -> 5 %), 예전 자동 헥사 메시를 새 방식으로 다시 만드는 `remesh_hex.bat` (`--remesh-hex`) - `수정내역_v28.md` 끝 참고
> v28 (2026-11-28): 모핑 도구 `morph_mesh.py` (같은 메시로 보어/바깥지름/길이/팔 폭 변형), 모델 INP 의 INNER/OUTER(rp_node/sw) 세트 사용, 자동 헥사 얇은 판 요소 다듬기 - `수정내역_v28.md` 참고
> v27.7 (2026-11-28): 자동 헥사에서 얇은 고무층(LHS bushing 코어 둘레)이 빠지던 문제 수정, 이전에 빠진 채 저장된 메시는 자동으로 다시 메시 - `수정내역_v27.md` 끝 참고
> v27.6 (2026-11-28): SolidMap 이 실패했을 때 저장되는 형상뿐인 .hm 을 `<모델>_SolidMap_geometry_only.hm` 으로 이름 변경, 헥사 메시 보는 법을 로그에 표시 - `수정내역_v27.md` 끝 참고
> v27.5 (2026-11-28): 모델 메시가 끝나면 그 모델의 Abaqus 해석을 바로 시작 (다른 모델 메시와 동시에), 메시가 있는 모델 먼저, `auto_out/progress.txt` 진행 상황, 같은 조건으로 실패한 자동 헥사는 다시 시도 안 함, 지난 실행이 중간에 끊겼으면 알림 - `수정내역_v27.md` 끝 참고
> v27.4 (2026-11-28): HyperMesh 'Fatal parsing error' 해결 - INP 숫자를 지수 표기(8e-06, 1e-08) 없이 고정소수점으로 씀, INP 자동 검사(`run/<모델>_inpcheck.txt`), 예전 INP 검사·고침 도구 `check_inp.py` - `수정내역_v27.md` 끝 참고
> v27.3 (2026-11-28): 자동 헥사에 '오목 모서리 둥글게' 시도 추가 -> 바깥 링 + 끝 립 형상(Part2, Part6, MID_POR) 통과 - `수정내역_v27.md` 끝 참고
> v27.2 (2026-11-28): 자동 헥사 품질 검사에 Abaqus 적분점(2x2x2) Jacobian 추가 + 뒤집힌 요소 구제 단계 - `수정내역_v27.md` 끝 참고
> v27.1 (2026-11-28): 자동 헥사가 꺼진 채로 조용히 실패하지 않게 함 - v26 config 의 hex_auto=false 기본값이 남아 있으면 자동으로 켜고, 직접 꺼 둔 경우 시작할 때 [주의] 표시 - `수정내역_v27.md` 끝 참고
> v27 (2026-11-27): 자동 헥사 기본 사용(`hypermesh.hex_auto: true`), 새 MID 부싱 4개 자동 헥사 메시·해석 완료 - `수정내역_v27.md` 참고
> v26 (2026-11-27): 헥사 0개 원인 정리(SolidMap 은 블록으로 나눈 솔리드만) + 자동 헥사 실험 기능 `hypermesh.hex_auto` (기본 꺼짐) - `수정내역_v26.md` 참고
> v25 (2026-11-27): **헥사 전용** - 메시는 YL_HEX_V6 순수 헥사(C3D8H)만 사용, Tetra 로 넘어가는 동작 완전 삭제 - `수정내역_v25.md` 참고
> v24 (2026-11-27): 헥사 메시 YL_HEX_V6 엔진 추가 - `수정내역_v24.md` 참고 (v24 에 있던 'Tetra 로 넘어가기'는 v25 에서 삭제)
> v23 (2026-11-25): 휜 중간절점 때문에 build 가 멈추던 오류 수정 - `수정내역_v23.md` 참고
> v22 (2026-11-24): 끝난 해석은 입력이 같으면 다시 안 돌림, 바뀌면 자동으로 다시 - `수정내역_v22.md` 참고
> v21 (2026-11-24): 깨진 CAD 용 최후의 메셔 TetWild 추가 (Part5/Part6) - `수정내역_v21.md` 참고
> v20 (2026-11-23): 연구실 YL_V10 (BatchMesher) 을 메시 단계로 통합 - `수정내역_v20.md` 참고
> v19 (2026-11-24): Part2 원인 확인(CATIA 찌꺼기 면) + gmsh '작은 면 직접 채우기'로 자동 메시 - `수정내역_v19.md` 참고
> v18 (2026-11-23): gmsh MeshAdapt(수리 없이) / 가벼운 수리 시도 추가 (Part2) - `수정내역_v18.md` 참고
> v17 (2026-11-23): gmsh 형상 자동수리 + MeshAdapt 시도 추가 (Part2) - `수정내역_v17.md` 참고
> v16 (2026-11-23): OUTER 를 바깥 슬리브에 닿는 면만 잡도록 수정 (Part3/Part50 발산 원인) - `수정내역_v16.md` 참고
> v15 (2026-11-17): 요소크기 완전 고정 모드 (`mesh.fixed_size: true`) - `수정내역_v15.md` 참고
> v14 (2026-11-17): 발산 원인(납작한 Tetra) 자동 보정, gmsh 주 메셔 옵션 - `수정내역_v14.md` 참고
> v13 (2026-11-17): 발산 시 자동으로 이어서 계산, 중단된 ODB 추출, solid 없는 STEP 메시 - `수정내역_v13.md` 참고
> v12 (2026-11-13): 원통이 아닌 형상도 축/원점(0,0,0)/INNER/OUTER 자동 판별 (`shape_mode: general`) - `수정내역_v12.md` 참고
> v11 (2026-11-13): 모델당 ODB 1개에 모든 스웨징 x 하중방향 (`odb_mode: single`) - `수정내역_v11.md` 참고
> v10 (2026-11-13): Abaqus Job 이 2초 만에 끝나던 문제 수정 - `수정내역_v10.md` 참고
> v9 (2026-11-12): bushing.stp 'tetmesh 0개' 오류 수정 - `수정내역_v9.md` 참고. 권장: `pip install gmsh`

# YL_AUTO : 부싱 정특성 자동 해석 파이프라인

모델(CAD)과 물성(시험데이터 또는 Ogden 계수)을 넣으면 아래 과정을 사람 손 없이 끝까지 진행한다.

> **처음 쓰는 사람은 [사용설명서.md](사용설명서.md) 부터 읽을 것.** 설치 → 점검 → 실행 → 결과 확인 → 문제 해결 순서로 정리되어 있다.

```
CAD(.stp 등) ──► 자동 헥사 (core/grid_hex.py : 단면 쌓기 + 경계층, 블록 분할 불필요, 2.0 mm)
                  └► 안 되면 HyperMesh SolidMap (YL_HEX_V6_PURE_2mm.tcl). 솔리드가 여러 개인 STEP 은 SolidMap 먼저
                     (둘 다 안 되는 모델은 실패로 끝남. Tetra 로 넘어가지 않음)
             ──► 메시 INP 에 바로 INNER / OUTER / LOAD_RP(0,0,0) 넣기 (축 +Y 정렬, 1/2·1/4 모델은 거울로 펼침, 다시 읽어 확인)
                  └► Job INP (스웨징 5단계 × X/Y/Z), 요소 C3D8RH (또는 C3D8)
             ──► Abaqus 실행 (.odb) → abaqus python 으로 ODB 에서 LOAD_RP 하중-변위 추출
             ──► 강성 계산 + 자동 QC + 학습용 데이터셋(summary.csv, curves.csv) + 그래프
```

## 폴더 구성

| 경로 | 내용 |
|---|---|
| `run_pipeline.py` | 전체 실행기 (단계별 실행·재시작 가능) |
| `config_abaqus.json` | 연구실 PC 실사용 설정 (HyperMesh + Abaqus) |
| `config_abaqus_smoketest.json` | HyperMesh 없이 Abaqus·ODB 추출만 점검하는 4 Job 설정 |
| `run_hex.bat` | [v30] **헥사 자동화. 더블클릭 한 번이면 끝** (환경 점검 → 메시 → 세트 → Abaqus → 결과 → 로그 묶기) |
| `check_env.py`, `run_all.bat` | 환경 점검, 실행용 배치 파일 (`run_all.bat` 은 config 의 `hypermesh.engine` 을 따름) |
| `collect_logs.py` | 실행 후 점검용 파일만 zip 으로 묶음 (ODB 제외, 이 파일만 보내면 됨) |
| `remesh_hex.bat` | 메시와 세트까지만 (해석은 안 함). 예전 방식(v28, v29)으로 만든 자동 헥사 메시는 새 방식(v30)으로 다시 만듦 |
| `run_morph_demo.bat`, `morph_table.py` | 모핑 한 번에 해 보기 (템플릿 INP 끌어다 놓기 -> 변형 메시 -> 해석 -> 형상별 강성 표) |
| `morph_mesh.py`, `core/morph.py` | 템플릿 헥사 메시 모핑 (절점/요소 번호 그대로 설계 변형 메시 생성, 모핑 학습 데이터용) |
| `check_inp.py` | INP 검사 (Abaqus/HyperMesh 가 읽을 수 있는지), HyperMesh 오류 줄 번호의 내용 보기, 예전 INP 의 지수 표기 숫자 고치기 (`--fix`) |
| `core/model_sets.py` | [v30] 메시 INP 에 INNER / OUTER / LOAD_RP 를 넣고 확인 |
| `core/partial_model.py` | [v30] 1/2, 1/4 로 잘라 그린 모델을 거울로 펼쳐 온전한 부싱으로 |
| `core/shape_general.py` | 관통 구멍으로 축, 원점, INNER, OUTER 찾기 |
| `hypermesh/YL_HEX/YL_HEX_V6_PURE_2mm.tcl` | 연구실 헥사 메시 원본 (SolidMap. 자동 헥사가 안 될 때, 또는 블록으로 나눈 CAD 일 때 씀. HyperMesh 에서 단독 실행도 가능) |
| `core/yl_hex.py` | 헥사 메시 실행 래퍼 (설정 창 없이 hmbatch 로 '헥사 + 3D' 실행, 결과 판정) |
| `core/grid_hex.py` | [v30] **기본 메시 엔진.** 자동 헥사의 순서와 검사 (블록 분할 없이 순수 헥사 : 단면 사각형을 축 방향으로 쌓고 겉면 한 겹을 CAD 에 맞춤). 단계별 파일은 아래 네 개 |
| `core/hex_cad.py` | 자동 헥사 1 단계 : CAD 를 삼각형 표면으로, 날카로운 모서리와 쌓을 축 찾기 |
| `core/hex_section.py` | 자동 헥사 2 단계 : 단면을 반듯한 사각형으로 나누기 (대칭 형상은 정확히 대칭) |
| `core/hex_stack.py` | 자동 헥사 3 단계 : 층층이 쌓고, 형상 안의 칸만 골라, 겉면에 헥사 한 겹 씌우기 |
| `core/hex_relax.py` | 자동 헥사 4 단계 : 절점을 옮겨 요소 모양을 고르게 펴고, 가장 나쁜 요소를 끌어올리기 (겉면 절점은 CAD 위에서만) |
| `core/hex_tools.py` | 위 단계가 같이 쓰는 도구 (요소 품질, 부피, INP 쓰기, 그림) |
| `core/grid_hex_v28.py` | 예전 자동 헥사 (v28.7 그대로). 새 방식이 안 될 때만 예비로 씀 |
| `hypermesh/YL_V10/`, `hypermesh/YL_V5_batch.tcl` | Tetra 메셔 (`hypermesh.engine` 을 `v10` 으로 직접 적었을 때만 사용) |
| `core/inp_mesh.py` | INP 읽기, 요소 검사·보정, 축 정렬, INNER/OUTER 선택 |
| `core/ogden.py` | Ogden N=3 피팅(시험데이터)과 Drucker 안정성 점검 |
| `core/inp_writer.py` | 메시 전용 INP와 Job INP 작성 |
| `core/inp_check.py` | INP 검사기 (숫자 형식, 번호 중복, 없는 절점/세트 참조) |
| `core/runners.py` | hmbatch / Abaqus / CalculiX 실행, 완료 판정 |
| `core/results.py` | 강성 계산, QC, 데이터셋, 그래프 |
| `abaqus_scripts/extract_odb.py` | ODB → CSV (Abaqus Python, 2019 Py2.7 / 2024 Py3 공용) |
| `test/` | 가상 부싱 생성기, CalculiX 검증 설정과 결과 |

## 해석 조건 정의

| 항목 | 정의 |
|---|---|
| 축 | 원본 축(auto 판별 또는 지정)을 **무조건 +Y** 로 회전. 반경 방향 = XZ 평면 |
| LOAD_RP | (0,0,0) = 보어 중심에 생성, 노드번호 = 고무 최대 노드번호 + 1. `mesh/<모델>_hm.inp` 와 `run/<모델>_mesh.inp` 에 모두 들어 있음 |
| INNER | 바깥 법선이 축을 향하는 경계면 중 최소 반경 띠 (r ≤ r_min + inner_tol) → `*Rigid Body, ref node=LOAD_RP, tie nset=INNER` (연구실 modeling_AN_M1.inp 방식). `inner_constraint: "coupling"` 이면 `*Coupling, *Kinematic` |
| OUTER | 바깥 법선이 바깥을 향하는 경계면 중 최대 반경 띠 (r ≥ r_max − outer_tol). 헥사는 [v30] 바깥 슬리브가 실제로 닿는 높이까지만 (끝의 스토퍼 패드는 뺌) |
| 스웨징 | Step-1, OUTER 노드에 반경 변위 u_r = SW (XZ 평면), u_y = 0. SW = 0, +1, +2, −1, −2 mm. **+ = 바깥으로 늘어남, − = 안쪽 압축** (`swaging_outward_positive` 로 반전 가능) |
| 정특성 | Step-2, OUTER 고정 상태에서 LOAD_RP 를 X/Y/Z 로 변위 제어 (기본 2 mm), 나머지 자유도 0 |
| 재료 | `*Hyperelastic, ogden, n=3` (Abaqus 정의 μi, αi, D1~D3) |
| 요소 | C3D8RH (1차 육면체, 감차적분 + 하이브리드, 2.0 mm). `mesh.hex_elem_type` 또는 `--elem C3D8` 로 바꿈. Tetra(C3D10H)는 `hypermesh.engine: "v10"` 일 때만 |
| 기타 | NLGEOM=YES, Job 이름 `모델_E요소크기_SW스웨징_방향` 예: `M01_Ep2p0_SWm1p0_XP` |

연구실 실행기 호환용으로 `rp`, `rp_node`, `sw` 셋 이름도 같이 만든다(`lab_aliases`).

## 실행 방법 (연구실 PC, Windows)

1. Python 3.9 이상에 `pip install numpy scipy matplotlib gmsh cadquery-ocp` (뒤 두 개는 자동 헥사용)
2. `config_abaqus.json` 에서 `hypermesh.exe`, `abaqus.cmd` 경로 확인
3. 환경 점검: `python check_env.py config_abaqus.json`
4. **Abaqus·ODB 점검 먼저**: `run_all.bat smoke` (= `python run_pipeline.py config_abaqus_smoketest.json`) → `smoke_out/qc_report.md` 확인
   끝나면 `smoke_out/YL_logs_날짜.zip` 이 생긴다. 문제 있으면 이 zip 을 보내면 된다.
5. CAD를 `models/` 에 넣고 `run_hex.bat` 더블클릭 (= `python run_pipeline.py config_abaqus.json --hex --remesh-hex`)

단계만 따로 실행할 수 있다.

```
python run_pipeline.py config_abaqus.json --stage mesh,build        # INP 까지만
python run_pipeline.py config_abaqus.json --stage run,extract,report # 해석과 결과만
python run_pipeline.py config_abaqus.json --only M01 --force         # 특정 모델 다시
python run_pipeline.py config_abaqus.json --hex --elem C3D8 --work auto_out_C3D8   # 요소만 C3D8 로 바꿔 따로 비교
```

이미 끝난 Job 은 건너뛰므로 중간에 끊겨도 같은 명령으로 이어서 돌릴 수 있다.

## 물성 입력

- 시험데이터 방식: 2열 CSV `nominal_strain, nominal_stress(MPa)`. 단축(uniaxial), 등이축(biaxial), 평면(planar) 중 있는 것만 넣으면 된다. 세 가지를 모두 넣을수록 대변형 예측 오차가 줄어든다.
- 피팅은 상대오차 최소화, 300개 시작점 탐색 후 상위 8개 정밀 수렴, μi·αi > 0 강제, `stable_range`(기본 λ 0.2~5) 안에서 Drucker 안정 조건을 벌점으로 강제한다.
- 피팅 결과(R², 오차, 안정 구간)는 `auto_out/materials_ogden3.json` 에 저장된다.
- 계수를 이미 알면 `"ogden3": {"mu": [...], "alpha": [...]}` 로 직접 넣는다.
- 공개하면 안 되는 물성은 config 에 `"file": "materials/이름.json"` 만 적고 숫자는 그 파일에 둔다. 현재 기본 물성 `FJ5045` 가 이 방식이다. `materials/FJ5045.json` 은 저장소에 없으므로 (git 이 무시함) 따로 받아 둔 파일을 넣거나 직접 만든다. 없으면 무엇이 없는지 알려 주고 멈춘다.
- 압축성: `bulk_modulus`(MPa) 또는 `poisson` 또는 `D` 직접 입력. 미입력 시 D=0(완전 비압축).
- `materials/TEST_RUBBER_*.csv` 는 검증용 **가상 데이터**다. 실제 시험값으로 교체해야 한다.

## 결과물

| 파일 | 내용 |
|---|---|
| `auto_out/<tag>/run/*.odb` | Abaqus 결과 |
| `auto_out/<tag>/run/<job>_RP.csv` | LOAD_RP 증분별 U1~U3, RF1~RF3 |
| `auto_out/<tag>/model_info.json` | 축 정렬, INNER/OUTER 통계, 메시 품질, 형상 특징값 |
| `auto_out/<tag>/<tag>_FD.png` | 방향별 하중-변위 곡선 (스웨징별) |
| `auto_out/dataset/summary.csv` | Job 1개 = 1행: 형상 특징값 + 물성 + 스웨징 + 방향 → 강성(K_secant, K_initial, K_25/50/75, K_tangent_end) |
| `auto_out/dataset/curves.csv` | 학습용 전체 곡선 (job, u, F) |
| `auto_out/qc_report.md` | 자동 QC 결과 |

## 자동 QC 항목

- Abaqus 정상 종료 (`.sta` 의 COMPLETED SUCCESSFULLY, `***ERROR` 검색)
- 하중 스텝 끝까지 진행(step time = 1)과 목표 변위 도달
- 곡선 점 수, 하중 단조 증가, 강성 > 0
- 스웨징 후 LOAD_RP 잔류 반력
- 모델 단위: Kx/Kz 대칭성(축대칭 형상이면 1에 가까워야 함), 스웨징에 따른 강성 경향

## 학습 데이터 늘리기

- `models_glob` 에 모델을 계속 추가하면 자동으로 전부 돈다.
- `mesh.elem_sizes` 에 `[2.0, 1.5, 1.0]` 처럼 여러 값을 넣으면 메시 수렴 확인용 데이터가 같이 나온다.
- `load.signs` 를 `[1, -1]` 로 하면 ± 방향 모두, `amplitude_mm` 으로 하중 범위를 바꿀 수 있다.
- 여러 물성은 `materials` 에 추가하고 모델별 `"material"` 로 지정한다.

## 아직 실제 장비에서 확인하지 못한 부분

이 코드는 HyperMesh·Abaqus 가 없는 환경에서 작성했다. 아래는 연구실 PC 첫 실행 때 확인이 필요하다.

1. `hmbatch.exe -tcl` 로 YL_V5 가 끝까지 도는지 (`mesh/hm_log.txt`, `hm_status.txt`). HM 버전에 따라 `*geomimport` 옵션 문자열이 다를 수 있다.
2. `*feoutputwithdata` 출력 INP 위치와 요소 종류. Python 쪽에서 tet4/tet10, 절점 순서, 체적 부호를 다시 검사·보정하므로 HM 쪽 요소 타입 설정은 결과에 영향이 없다.
3. Abaqus 에서 `*Coupling` + C3D10H + Ogden N=3 Job 이 경고 없이 도는지 → `config_abaqus_smoketest.json` 으로 먼저 확인.
4. ODB 의 history region 이름 (`Node PART-1-1.<RP번호>`). 못 찾으면 field output 으로 자동 대체한다.

## 샌드박스 검증 결과 (CalculiX 2.21 대체 실행)

HyperMesh·Abaqus 가 없는 환경이라 메시는 gmsh 로 만든 tet10 INP(`test/models/`)를 넣고,
솔버만 CalculiX 로 바꿔(`test/config_test_ccx.json`, `solver: ccx`) 같은 파이프라인을 끝까지 돌렸다.
물성은 가상 Ogden 시험데이터(1% 노이즈)이므로 **수치 자체는 의미 없고 흐름·경향 확인용**이다.

- 2 모델 × 스웨징 5 (0, +1, +2, −1, −2 mm) × X/Y/Z = 30 Job, 30/30 수렴, QC 전부 OK
- 축 자동 판별: BUSH_PLAIN(원래 Z축) → +Y, BUSH_VOID(원래 X축) → +Y 로 회전 확인
- INNER/OUTER 면적: 2501 / 6278 mm² (이론 2513 / 6283), VOID 7033 (이론 7037)
- Ogden N=3 피팅: 초기전단 μ0 = 0.4251 MPa (가상데이터 참값 0.422), 상대오차 RMS ≈ 1 % (= 노이즈 수준)
- SW0 축방향 K = 109.0 N/mm, 장부싱 이론식 2πGL/ln(ro/ri) = 116.6 N/mm (−6.5 %, 끝단 자유면 효과)
- 축대칭 PLAIN: Kx/Kz = 0.998–1.002 (대칭 확인), VOID: Kx/Kz = 2.1–3.0 (공극 방향 차이)
- 스웨징 경향: −(압축)일수록 반경방향 K 증가 (PLAIN X: 664 → 568 → 468 → 370 → 284 N/mm, SW −2 → +2)

| 모델 | SW(mm) | Kx | Ky(축) | Kz |
|---|---|---|---|---|
| PLAIN | −2 | 664.5 | 88.5 | 663.3 |
| PLAIN | −1 | 568.9 | 102.2 | 568.1 |
| PLAIN | 0 | 467.8 | 109.0 | 468.1 |
| PLAIN | +1 | 369.9 | 110.6 | 370.5 |
| PLAIN | +2 | 283.9 | 108.9 | 284.5 |
| VOID | −2 | 449.4 | 54.6 | 151.4 |
| VOID | −1 | 375.0 | 59.4 | 139.6 |
| VOID | 0 | 309.4 | 62.4 | 124.4 |
| VOID | +1 | 254.1 | 63.9 | 110.2 |
| VOID | +2 | 208.9 | 64.5 | 98.3 |

(단위 N/mm, 0→2 mm 할선강성. 결과: `test/out_ccx/qc_report.md`, `dataset/summary.csv`, `*_FD.png`)

압축 스웨징에서 축방향 K 가 오히려 줄어드는 것은 가상 물성(Ogden 2항 μ<0)과 ν=0.49 설정 영향일 수 있어
실물성으로 다시 봐야 한다. CalculiX 는 C3D10H 가 없어서 C3D10 + ν=0.49 로 돌렸고, Abaqus 설정은 C3D10H + K=2000 MPa 이다.

### FJ5045 (연구실 물성) 로 다시 돌린 결과

`test/config_test_ccx_FJ5045.json`, 같은 2 모델 × 스웨징 5 × X/Y/Z = 30 Job → **30/30 수렴**.
FJ5045 계수는 Drucker 안정성 점검(단축·등이축·평면, λ 0.1~10)에서 전 구간 안정.
강성 값을 적으면 물성을 거꾸로 계산할 수 있어서 여기에는 비율만 적는다 (물성 파일이 있으면 위 설정으로 다시 돌려 볼 수 있다).

- SW0 축방향 강성은 장부싱 이론식보다 5.8 % 낮음 (끝단 자유면 효과)
- PLAIN SW−2 X 에서 u ≈ 1.83 mm 부근 하중이 0.06 % 순간 감소 + 증분 급감 → QC 가 `monotonic_force:WARN` 으로 잡음.
  스웨징 2 mm + 횡변위 1.83 mm 로 압축측 두께가 약 25 % 줄어든 상태라 국부 요소 찌그러짐으로 보임(4 mm 조대 메시). 2 mm 메시에서 다시 확인 필요.
- 압축 스웨징에서 축방향 K 가 줄어드는 경향은 FJ5045 에서도 같음. 반경방향으로 눌린 상태(λr < 1)에서 r-y 전단 접선강성이 대략 μλr² 로 줄어드는 효과로 설명되지만, 실험값과 비교 확인은 아직 안 함.

### 실제 CAD 로 점검 (2026-11-09, 샌드박스: gmsh + CalculiX)

- CAD 면의 대부분이 끝면의 아주 낮은 양각 글자와 작은 점 표시였다. 글자를 지우고(gmsh Boolean) 메시했다 (C3D10 155,808개, 방정식 89만 개)
- 축 자동 판별 X → +Y 회전 OK. INNER(원형이 아닌 구멍 전체), OUTER(바깥 원통)도 맞게 잡힘
- SW0 Y(축방향): 2 mm 까지 수렴, 거의 선형
- SW0 X(반경): 중간에 발산. 발산 절점은 끝면의 점 표시와 글자 자국 부근 → CAD 에서 각인 제거 필요
- CalculiX 는 절점 30만 개라 전체 평균 힘이 매우 작아(~5e-4 N) 기본 수렴판정이 안 맞음 → `steps.ccx_controls` (CalculiX 전용, Abaqus INP 에는 안 들어감) 로 완화

- 코드 구조와 내부 동작 설명: [코드설명서.md](코드설명서.md)
