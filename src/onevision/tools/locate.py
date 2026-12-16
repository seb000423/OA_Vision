"""위치 찾기 도구: 영상 정렬 (기능명세서 3장 '영상 정렬: 회전·이동 변환으로 기준 영상 생성', 도포 흐름 '촬영 → 정렬').

부품이 놓일 때마다 조금씩 옮겨지고 돌아가도, 결과 영상에서는 부품이 기준 영상과 같은 자리·각도에 있게 만든다.
→ 뒤 단계의 ROI·도포 영역을 기준 영상 위에서 한 번만 정하면 된다.

순서 (11/4 도포 모의 사진 19장으로 정함, docs/test/results/도포끊김_모의시험.md 7장):
1. 윤곽 찾기: 밝기 변화(Sobel 크기)가 기준보다 큰 선명한 경계만 모아 감싸는 직사각형(중심·각도)을 구한다.
   초점이 맞은 부품 면은 선명하고 바닥·바닥 표시 테이프는 흐려서 빠진다 (바닥 기울기 99.9%가 22, 부품 경계 수백).
   특징점 맞춤(ORB)은 부품과 같이 안 움직이는 바닥 테이프에 점이 몰려 틀렸다 → 쓰지 않음.
2. 대강 맞춤: 두 직사각형의 중심·각도 차이만큼 옮기고 돌린다. 크게 옮긴 사진은 4~8화소 남음.
3. 미세 맞춤(ECC, 두 영상이 가장 비슷해지게 이동·회전을 조금씩 고치는 방법): 기준 윤곽 안쪽만 비교한다.
   1/4 축소 영상에서 먼저 맞추고 원래 크기에서 다듬는다 (원래 크기만 쓰면 21mm 옮긴 사진이 7화소 어긋난 채 멈춤).
   19장 모두 경계 오차 중앙 0~1화소, 한 장 약 45~70ms (윤곽 찾기 약 85ms 별도).
   끄는 설정은 두지 않는다: 아끼는 시간은 약 50ms인데 대강 맞춤만으로는 4~8화소 어긋나 도포 끊김 같은 작은 결함
   검사에 쓰기 어렵고, 정렬 점수(판정)도 이 단계에서 나온다 (11/4 사용자 결정).

경계 세기 기준 범위 (19장에서 바꿔 가며 잼, 쇠자·기준 사진 빼고 17장): 40·60이면 바닥·테이프가 섞여 틀림,
120·240은 17장 모두 맞음, 400~800은 정렬은 맞지만 1~2장 오류·NG, 1200은 경계를 못 찾음. 조명이 바뀌면 다시 맞춘다.
작은 조각을 버리는 설정은 두지 않았다: 기준을 높이면 부품 경계가 작은 조각으로만 남는데, 300화소 미만을 버리던
첫 판에서는 이 조각까지 버려져 600에서 17장 모두 실패했다. 버리지 않으니 800까지 맞음.

4. 뒤집힘: 직사각형 윤곽은 180° 뒤집어도 같으므로 대강 맞춤을 두 방향으로 해 미세 맞춤 점수가 높은 쪽을 쓴다.
   11/11 시안 사진 합성 회전(15°마다 한 바퀴): 한 방향만 볼 때 180~345°는 거꾸로 맞춰져 점수가 약 0.17 낮았음.
   미세 맞춤을 두 번 하므로 한 장 약 45~70ms 더 걸림.

5. 비교 테두리 폭: 0보다 크면 미세 맞춤과 점수에 윤곽 안쪽 테두리 띠(그 폭)만 쓴다.
   11/13 실제 페이스트 부품: 기준(윗면, 슬롯 안 빗살 철선)과 반대 면(슬롯 안 원통)은 슬롯 안이 전혀 달라
   윤곽 안 전체로 맞추면 점수 0.082·테두리가 크게 어긋났다. 테두리 띠 80화소만 쓰니 점수 0.902·테두리가 겹쳤다
   (150화소 0.724, 250화소 0.313 — 넓힐수록 슬롯 안이 섞임). 슬롯 안은 검사 대상이 아니므로 비교에서 뺀다.
   점수도 테두리만 보므로, 낮은 점수 = 부품 테두리가 없음(부품 없음·다른 물건)이고 조금 삐뚤게 놓인 것으로는
   떨어지지 않는다.

6. 회전 허용 범위: 두 방향 후보 중 부품 회전(기준 대비)이 이 각도를 넘는 후보는 버린다. 180이면 둘 다 본다(예전과 같음).
   11/13 실제 페이스트 부품 윗면 top_004(정상)는 테두리가 앞뒤로 비슷해 180° 뒤집힌 후보가 점수 0.821로 뽑혀
   도포 띠가 엉뚱한 자리에 놓여 끊김 2(NG). 90이면 0°에 가까운 후보를 써서 끊김 0. 부품을 놓는 회전은
   11/11 정상 시안 최대 약 12°, 11/13 실제 부품 12장 -37~11°였다.
   둘 다 범위 밖이면 점수 0 → 검사 불가 (범위 밖을 OK로 두지 않음).
   정렬 점수가 최소 점수 밑이면 NG가 아니라 검사 불가(ERROR, PLC 3 재촬영) (11/27 결정).
   반대로 일부러 뒤집어 놓는 일이 있으면(11/11 시안 뒤집기 시험) 180으로 둔다.

7. 크기 맞춤 (기본 끔, 11/23): 켜면 대강 맞춤 때 부품 윤곽(회전 사각형) 넓이를 기준 윤곽 넓이와 같게 키우거나 줄인다
   (배율 = √(기준 넓이 ÷ 지금 넓이)). 카메라가 위아래로 밀리면 부품이 몇 % 크거나 작게 찍히는데, 이동·회전만 맞추면
   도포 띠가 부품 끝으로 갈수록 어긋나 정상이 끊김으로 나온다. 11/20 카메라를 친 뒤 크기 차이 약 1.5%.
   11/23 시험(11/13·11/20 사진 15장을 0.97~1.03배, r11): 끄면 15장 중 7~12장(1.00배만 15), 켜면 모든 배율 15/15.
   r12(도포 밝기 맞추기도 켬, 검사 불가 끔)로 0.95~1.08배 9가지 135번 중 133번 정답(틀린 2번 = 경계인 top_004),
   잰 크기 비율은 실제 배율 ±0.8% 안.
   미세 맞춤(ECC)은 그대로 이동·회전만 다듬는다 (배율은 윤곽 넓이로 정한 값).
   '크기 비율'(지금 부품 크기 ÷ 기준)이 허용 크기 변화(기본 ±10%) 밖이면 그 항목이 ERROR(검사 불가)가 된다:
   카메라가 크게 밀렸거나 다른 부품이 놓인 것이므로 억지로 맞춘 영상으로 판정하지 않는다.
   10% = 시험에서 맞은 ±8% 바로 바깥 (처음 둔 5%는 시험한 0.95·1.05배 정상 사진을 검사 불가로 만듦).

8. 놓은 자리 보정 (기본 0 = 안 함, 11/23): 정렬은 부품 바깥 테두리로 맞추는데, 부품을 기준 자리에서 옆으로 옮겨
   놓을수록 검사 면(슬롯·페이스트)이 테두리 대비 반대쪽으로 밀려 보인다. 맞춘 뒤 영상을 '이동 X·Y × 비율(%)'만큼 더
   옮겨 검사 면을 기준 자리로 되돌린다. 11/23 격자 면 양품·불량 사진(정렬 뒤 슬롯 벽 12곳 가운데값, 돌리지 않은 8장):
   밀림 = 5.1 − 0.0197 × 이동 X(남는 오차 최대 2.2 px), 11/13 사진 5장도 기울기 0.0197로 같음 → 가로 1.97%.
   예: 왼쪽으로 398 px 옮겨 놓은 top_004는 슬롯이 약 8 px 밀려, 띠에 꽉 찬 2번 라인 폭이 좁게 재져 양품 NG였음.
   원인(보는 각도 또는 바닥 자리 표시 테이프에 걸쳐 기욺)은 확인 안 함 → 카메라 높이·바닥이 바뀌면 다시 잰다.
   세로는 슬롯 끝을 믿을 만하게 잴 수 없어 확인하지 못함 → 따로 두고 0.

9. 짧은 윤곽 다시 찾기 (크기 맞춤을 켰을 때, 11/27): 부품을 놓은 자리·각도에 따라 먼 쪽 끝 테두리가 흐려
   경계 세기 기준 밑으로 떨어지면 윤곽이 짧게 잡힌다. 그러면 크기 배율과 중심이 같이 틀려 미세 맞춤이 실패한다
   (정렬 점수 0 → 검사 불가). 긴 변 비율(지금 ÷ 기준)이 짧은 변 비율보다 3% 넘게 작으면(= 긴 쪽만 잘림) 경계
   세기를 5/6 → 4/6 → 3/6로 낮춰 다시 찾는다(긴 변이 '기준 긴 변 × 짧은 변 비율'에 가장 가까운 윤곽).
   카메라가 밀려 부품이 통째로 작게 찍힌 것은 두 변이 같이 줄어 다시 찾지 않는다 (11/26 새 세팅 사진: 긴 변
   0.877·짧은 변 0.871). 처음 윤곽과 다시 찾은 윤곽으로 둘 다 맞춰 보고 정렬 점수가 높은 쪽을 쓴다 (다시 찾은
   윤곽이 늘 낫지는 않음: 긴 변만 3.7% 짧았던 정상 사진은 다시 찾은 윤곽으로 점수가 낮아지고 NG가 됐음).
   11/26·11/27 웨이브핀 기준사진 93장(r37, 세기 120, 기대 = 기준 × 세팅 크기 비율 0.899): 제대로 맞은 82장은
   긴 변 −5.5 ~ +1.1%, 검사 불가 11장은 −6.3 ~ −15.3%이고 짧은 변은 대부분 0 ~ +2%. 세기 80이면 10장,
   60이면 11장 모두 긴 변 −3.4% 안. 정상 사진은 40까지 낮춰도 +2.6% 안(바닥으로 안 번짐). 다시 찾을 때만
   한 장 약 0.2초 더 걸림. 짧은 윤곽만 다시 찾으므로 바닥·테이프가 섞이는 낮은 세기(11/4: 40·60)를 늘 쓰지 않는다.

10. 윤곽만 맞으면 NG (기본 끔, 11/27 개발 PC 작업을 그대로 옮김): 크기 맞춤을 켰을 때만 씀. 부품 윤곽·크기·회전은
   맞는데 기준 영상과 무늬가 달라 정렬 점수가 모자란 사진(도포 안 된 부품 등)을 검사 불가(ERROR)가 아니라 NG로 낸다.
   부품이 없거나 크기가 범위 밖이면 그대로 검사 불가.

11. 속도 (11/29, 서버에서 기준사진 24장): 정렬이 한 검사의 대부분(1.1~2.1 s)이었다.
   ① 뒤집힌 후보 미리 버리기 (설정 없음, 늘 켬): 대강 맞춤 회전이 회전 허용 범위 + 15°를 넘는 후보는 미세 맞춤을
      하지 않는다. 미세 맞춤은 몇 도만 고치므로 그런 후보는 어차피 범위 밖이라 버려졌다 → 결과 같고 시간 약 −45 %
      (레시피 모두 회전 허용 범위 90°). 180°로 두면 예전처럼 두 후보 다 본다. 둘 다 범위 밖이면 덜 돈 후보 하나만
      맞춰 영상을 내고 점수 0 (예전과 같음).
   ② 정밀 맞춤 1/2 배율 (기본 끔): 미세 맞춤 둘째 단계를 원래 크기 대신 1/2 크기에서 한다. ①과 같이 쓰면 약 −70 %,
      정렬 차이는 대부분 1 px 밑. 켜기 전에 정상·불량 사진으로 판정이 같은지 확인한다.
   ③ 둘째 단계 반복 상한 10 (설정 없음, 늘 켬, 12/8): 미세 맞춤 둘째 단계(원래 크기)는 반복 한 번이 무겁고, 사진에
      따라 100번 가까이 돌아 정렬이 최대 약 4 s까지 튀었다. 첫 단계(1/4 크기)가 이미 6~16 px 안으로 맞춰 주므로
      둘째 단계는 10번이면 거의 다 맞는다. 12/8 사무실 PC, 현장 기준사진 112장 × 끊김·덮임 설정 + 현장 12/8 사진
      = 240건: 판정 모두 같음, 정렬 평균 0.56 → 0.34 s, 가장 긴 것 약 4.0 → 0.93 s, 위치 차이 최대 5.7 px,
      점수는 최대 0.005 낮아짐. 둘째 단계를 아예 빼면(점수만 계산) 판정이 달라져 못 씀. 첫 단계는 100 그대로.
   ④ 정밀 맞춤 생략 점수 (기본 0 = 안 씀, 12/10): 로봇이 부품을 늘 거의 같은 자리에 대 주면 첫 단계(1/4 크기)만으로
      이미 맞는다. 첫 단계 뒤에 둘째 단계와 같은 크기·같은 범위로 점수를 재서 이 값 이상이면 둘째 단계를 하지 않고
      그 점수를 정렬 점수로 낸다. 밑이면 예전처럼 둘째 단계를 한다 (③은 그대로). 12/10 사무실 PC, 12/8 현장 사진
      5장(기준에서 0~5 px): 둘째 단계를 빼도 판정 같음, 정렬 평균 396 → 258 ms, 라인 덮임 차이 최대 0.2 %p,
      가장 긴 끊김 차이 최대 1 px. 많이 벗어난 사진은 ③의 240건에서 판정이 달라졌으므로 값은 정렬 최소 점수보다
      충분히 높게, 켜기 전에 정상·불량 사진으로 판정이 같은지 확인한다.

12. 넓게 찾기 (기본 끔, 11/29): 부품을 놓는 자리·각도가 크게 다르면 먼 쪽 끝 테두리가 흐려 윤곽이 짧게 잡힌다
   (11/27 기준사진: 윤곽 긴 변 1040~1401 px, 실제는 약 1400). 그러면 윤곽 넓이로 정한 크기 배율과 중심이 틀려
   미세 맞춤이 실패한다 (정렬 점수 0). 윤곽 각도는 대체로 맞으므로, 켜면 그 각도 둘레에서 회전·크기·위치를
   줄인 영상끼리 비슷한 정도(정규화 상관)로 다시 찾아 대강 맞춤을 만든다:
   ① 1/16 영상: 각도 ±8°(4° 간격) × 크기('세팅 크기 비율' 둘레 허용 범위, 0.04 간격), 위치 ± 긴 변 25%.
   ② 1/8 영상: 크기 ±3%(0.01 간격) → 각도 ±3°(1° 간격) 차례로 다듬음.
   비교 자리는 테두리 폭과 상관없이 기준 윤곽 안쪽 전체다 (테두리 띠만 보면 크기를 바꿔도 비슷한 정도가
   여러 군데서 높아 6%까지 틀린 크기가 뽑혔다. 미세 맞춤은 그대로 테두리 폭을 씀).
   ③ 미세 맞춤(테두리 폭 사용)이 실패하거나 점수가 최소 점수 밑이거나 중심을 긴 변의 4% 넘게 옮기면, 윤곽 안
     전체로 다시 다듬어 점수가 높은 쪽을 쓴다 (멀리 옮긴 것은 버림). 놓인 각도에 따라 밝게 보이는 테두리 선이
     달라져, 검사 면은 맞았는데 테두리 띠 점수만 낮은 사진이 있었다 (웨이브핀 gap_008 −36°: 띠 0 → 전체 0.49).
   크기 맞춤을 켰으면 '크기 비율'은 여기서 찾은 값이고, 짧은 윤곽 다시 찾기(9)는 하지 않는다. 끄면 크기 1배로 찾음.
   11/27 양품 사진을 기준으로 다시 등록해 기준사진 41장(서버):
   정렬 점수가 최소 점수(0.35) 밑인 사진 18 → 6장(①②만) → 0장(③까지),
   양품 OK 7/23 → 16/23, 끊김 불량 18장은 그대로 모두 NG. 정렬 시간 약 +60 ms (후보마다 약 30 ms + 축소 25 ms).
   남는 한계: 기준보다 60° 넘게 돌려 놓은 양품은 9장 중 2장만 OK. 조명이 한쪽에서 비춰 돌리면 밝은 테두리·
   페이스트 밝기가 달라지고 부품 높이 때문에 테두리와 검사 면이 어긋나 보인다 → 정렬로는 못 고침.
   부품을 기준과 비슷한 각도(±30° 안: 7장 중 6장 OK)로 놓는 것이 전제.

13. 부품 테두리로 윤곽 잡기 (기본 끔, 12/10): 예전 윤곽은 부품 뒤 그리퍼의 밝은 부분까지 한 덩어리로 잡아
   (12/10 단면 기준 영상 윤곽 1452×1409 px, 부품은 약 560×1200 px), 로봇이 다른 자세로 보여 주면 그리퍼 모양이
   달라져 시작 자리가 150~200 px 틀어졌다 (반대 자세 단면: 회전 9.7~11.9°, 크기 비율 0.83~0.87로 잘못 맞음).
   켜면 밝은 테두리로 빈틈없이 둘러싸인 안쪽 가운데 가장 큰 직사각형(영상의 2% 이상, 직사각형을 90% 이상 채움)을
   바깥으로 20 px 넓혀 윤곽으로 잡고 먼저 맞춘다. 닫힌 테두리가 안 나오면 경계 세기를 1·0.5·2배로 바꿔 다시 찾는다.
   테두리를 못 찾았거나 점수가 최소 점수 밑이거나 크기가 범위 밖이면 예전 윤곽으로도 맞춰 점수가 높은 쪽을 쓴다
   (테두리만 쓰면 12/10 현장 사진 49장 중 테두리가 안 닫힌 정상 사진 등 5장이 검사 불가로 바뀌었음).
   12/10 현장 사진: 반대 자세 단면이 회전 −0.4~−0.6°, 크기 비율 1.042로 맞음. 현장 v15 시험에서 반대로 온
   단면 모두 정렬 맞음. 면 구별·노출 맞춤·세팅 안내·크기 알람이 쓰는 윤곽은 예전 방식 그대로.
   자리 근처 단계 (12/10 현장 시험 뒤): 페이스트가 테두리 선을 덮으면 테두리가 안 닫혀 예전 윤곽으로 넘어갔고,
   예전 윤곽은 사진 전체를 보므로 지그 반사까지 잡았다 (단면 12:33·12:37 네 장: 회전 9.9°, 크기 0.83~0.84로
   검사 불가). 그래서 예전 윤곽으로 넘어가기 전에, 기준 영상의 테두리 윤곽을 80 px 넓힌 직사각형 안의 경계만으로
   윤곽을 잡아 테두리 기준과 먼저 맞춰 본다. 그래도 점수·크기가 기준 밖이면 예전 윤곽으로도 맞춰 셋 중 점수가
   가장 높은 것을 쓴다 (테두리 범위만으로는 틀리게 맞는 사진이 있음: 12/8 웨이브핀 13:21:35는 테두리 0.27·크기
   1.23, 사진 전체 0.94). 12/10 69장 + 12/8 16장 × 흔들림 8가지 = 680번: OK 493 → 514, 검사 불가 108 → 88,
   나빠진 사진 없음. 여유는 50·80·120 px에서 결과가 같고 200부터 나빠짐 (12/10 부품 자리 변동 최대 44 px).

14. 테두리 먼저 맞춤 (기본 끔, 12/11): 웨이브핀 설정 하나로 단면까지 검사하면(선임님 제안, 노출 바꾸는 시간을
   없애려고) 넓게 찾기(12)가 기준 영상(웨이브핀)의 핀 무늬와 단면 홈 무늬를 비교해 위치를 틀리게 골랐다
   (테두리는 맞게 찾았는데 정렬 점수 0~0.31 → 그리퍼까지 잡은 사진 전체 윤곽이 뽑힘. 12/10 단면 37장:
   OK 34·NG 3 → OK 15·NG 20·검사 불가 2). 켜면 ('부품 테두리로 윤곽 잡기'·'넓게 찾기'를 켰을 때만)
   ① 테두리를 찾은 후보는 넓게 찾기 없이 윤곽 넓이로 크기를 정해 바로 미세 맞춤한다 (테두리를 찾으면 자리·각도는
   이미 맞음. 넓게 찾기는 테두리를 못 찾는 사진을 살리려고 둔 것).
   ② 자리 근처 후보는 넓게 찾기에서 안쪽 전체 대신 테두리 띠(테두리 폭)만 비교한다 (안쪽 무늬가 기준과 달라도
   테두리는 같음. 넓게 찾기를 아예 빼면 테두리를 못 찾은 단면 123335가 검사 불가로 나빠졌음).
   ③ 사진 전체 후보는 그대로. 웨이브핀 설정(경계 세기 120) + 단면 밝기 × 0.695(노출 1927 → 1340 흉내):
   12/10 단면 37장 모두 단면 설정(r9)과 같은 판정. 웨이브핀 설정으로 웨이브핀(끔과 비교): 12/10·12/8 현장 36장 중
   실제 불량 130221 하나만 OK → NG, 11/26·11/27 기준사진(지금과 다른 카메라 자리) 95장 정답 74 → 75 (불량 3장
   맞게 NG, 양품 1126_good_003·010 틀리게 NG). 단면 설정(r9)으로 단면 37장은 켜도 판정 같음.
   넓게 찾기를 통째로 끄면 웨이브핀 기준사진 정답 74 → 51, 12/10 양품 4장이 검사 불가라 그 방법은 안 씀.

15. 부품 영역 (12/16 사용자): 기준 영상 위에 사람이 그린 부품 영역(다각형)과 제외 영역이 레시피에 있으면, 위
   1~14 (테두리 · 윤곽) 대신 영역 안 무늬만으로 맞춘다. 직사각형 테두리가 없는 부품(원형 · ㄱ자), 부품보다 큰
   지그 위에 놓인 부품, 경계가 흐린 부품도 맞추려고 (12/16 그림 부품 7가지: 지금 방식 OK 3 → 7, 어긋남 0.1 px 안).
   ① 넓게 찾기: 1/8 영상에서 영역 안 무늬를 영상 전체에서 찾음 (회전 ± '부품 영역 회전 찾는 범위' 2.5° 간격 ×
      크기 '세팅 크기 비율' ± 허용 크기 변화 0.04 간격, 정규화 상관).
   ② 미세 맞춤: 찾은 자리로 영상을 옮긴 뒤 영역 안만 ECC. 1/4 크기 이동·회전 → 1/2 크기 이동·회전·크기
      (닮음꼴로 고쳐 씀). 정렬 점수 = 마지막 ECC 점수 (영역 안이 기준 영상과 같은 정도).
   ③ 빠르게: 같은 기준 영상으로 바로 전에 맞춘 자리에서 ②만 먼저 해 보고, 점수가 0.6 이상이면 ①을 하지 않는다
      (로봇이 거의 같은 자리에 놓음). 첫 장 · 레시피를 바꾼 뒤 · 점수가 낮으면 ①부터.
   12/16 현장 ② 사진 27장 (컨테이너): 지금 방식 0.21 s, ①+② 0.39 s, ③ 0.14 s (첫 장 · 다시 찾을 때만 ①).
   우리 부품 (테두리에서 채운 영역 − 안쪽 90 px 제외): 12/14 236장 + 12/15 가짜 26 · 진짜 33장 = 387번 판정 모두 같음,
   부품 중심 차이 0.7 px 안. 제외 영역 없이 슬롯 안까지 넣으면 웨이브핀 · 단면 면이 바뀔 때 틀림 → 꼭 뺀다.
   크기 비율 · 정렬 최소 점수 · 놓은 자리 보정은 그대로 쓰고, 뒤집힘(4) · 회전 허용 범위(6)는 쓰지 않는다
   (회전은 영역 회전 찾는 범위 안에서만 찾음).

한계: 원근(부품이 기울어 옆면이 보임)은 바로잡지 않는다 (19장 모두 윤곽 크기 차이 0.5% 안이라 영향 작음).
테두리 폭을 쓰면 뒤집힘 판단도 테두리 모양만 본다 (테두리가 앞뒤 대칭이면 180° 뒤집힌 채 맞출 수 있음).
"""

import math
from collections.abc import Mapping

import cv2
import numpy as np
import numpy.typing as npt

from onevision.domain.errors import DomainError, ErrorCode
from onevision.domain.geometry import PartRegion, Unit
from onevision.domain.measurement import Limits, Measurement
from onevision.domain.tool import ParamSpec, ParamValue, PortSpec, PortType, ToolCategory, ToolSpec
from onevision.tools.base import Image, frozen, image_input

Outline = tuple[float, float, float, float, float]  # 중심 x, y, 긴 변, 짧은 변, 긴 변 각도(°, ±90 안)

VIEW_LEGEND = (("#00ff00", "초록 = 부품 윤곽으로 인정된 경계"), ("#ff0000", "빨간 상자 = 찾은 부품 윤곽"))
_CLOSE = np.ones((15, 15), np.uint8)  # 끊긴 경계 조각을 잇는 크기 (부품 경계 사이 틈 수 화소)
_MIN_SIDE = 48  # 기준 윤곽 짧은 변이 이보다 작으면 경계 세기 기준이 너무 높다고 봄 (미세 맞춤 안쪽 여백의 4배)
_INSET = 12  # 미세 맞춤에 쓸 기준 윤곽 안쪽 여백 (윤곽 바로 밖은 바닥이라 부품과 같이 안 움직임)
_MARGIN = 20  # 미세 맞춤 때 잘라 쓰는 범위를 윤곽 밖으로 넓히는 폭
_PYRAMID = 0.25
# 뒤집은 쪽 점수가 이만큼 넘게 높아야 뒤집음. 앞뒤 대칭 부품은 두 쪽 점수가 소수 셋째 자리만 달라 아무 쪽이나
# 고르면 각도가 180° 튐 (시험 그림 차이 0.001). 11/11 시안 사진 38장은 두 쪽 차이 0.02~0.17
_FLIP_GAIN = 0.01
_ECC_CRITERIA = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 100, 1e-5)
# 위 설명 11 ③: 미세 맞춤 둘째 단계(원래 크기)만 반복 상한 10. 첫 단계(1/4 크기)는 위 100 그대로
_FINE_CRITERIA = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 10, 1e-5)
# 짧은 윤곽 다시 찾기 (위 설명 9): 긴 변이 기대보다 이만큼 넘게 짧으면 경계 세기를 이 비율들로 낮춰 다시 찾음
_SHORT = 0.03
_SKIP_TURN = 15.0  # 위 설명 11 ①: 대강 맞춤 회전이 회전 허용 범위보다 이만큼 넘게 크면 미세 맞춤 안 함
_HALF = 0.5  # 위 설명 11 ②
_RETRY = (5 / 6, 4 / 6, 3 / 6)
# 넓게 찾기 (위 설명 12): (축소 배율, 윤곽 각도 둘레 각도 후보(°), 크기 배율 간격)
_WIDE_FIRST = (1 / 16, (-8.0, -4.0, 0.0, 4.0, 8.0), 0.04)
_WIDE_SECOND = (1 / 8, (-3.0, -2.0, -1.0, 0.0, 1.0, 2.0, 3.0), 0.01)
_WIDE_ZOOMS = 3  # 둘째 단계에서 크기를 위아래로 이만큼씩 더 봄 (0.01 간격 → ±3%)
_WIDE_DRIFT = 0.04  # 넓게 찾은 뒤 미세 맞춤이 중심을 기준 긴 변의 이 비율 넘게 옮기면 믿지 않음 (약 50 px)
_WIDE_REACH = 0.25  # 윤곽 중심 둘레로 위치를 찾는 폭 = 기준 긴 변의 이 비율 (끝이 잘린 윤곽은 중심이 그만큼 밀림)
# 부품 테두리로 윤곽 잡기 (위 설명 13)
_RIM_TRIES = (1.0, 0.5, 2.0)  # 닫힌 테두리가 안 나오면 경계 세기를 이 배율로 바꿔 다시 찾음
_RIM_AREA = 0.02  # 테두리 안쪽 넓이가 영상의 이 비율보다 작으면 부품이 아님 (슬롯 구멍 하나는 약 1%)
_RIM_FILL = 0.9  # 안쪽 넓이 ÷ 감싸는 직사각형 넓이가 이보다 작으면 직사각형 부품 테두리가 아님
_RIM_PAD = 20.0  # 안쪽 경계에서 바깥으로 이만큼 넓혀 테두리 선까지 윤곽에 넣음 (화소)
# 부품 영역 (위 설명 15)
_REGION_COARSE = 1 / 8
_REGION_TURN_STEP = 2.5
_REGION_ZOOM_STEP = 0.04
_REGION_KEEP = 0.6  # 바로 전 자리에서 미세 맞춤만 한 점수가 이 값 이상이면 넓게 찾지 않음
_RIM_NEAR = (
    80.0  # 테두리로 못 맞추면 기준 테두리 윤곽을 이만큼 넓힌 안의 경계로 다시 잡음 (화소, 자리 변동 44의 약 2배)
)


def sharp_edges(image: Image, strength: float) -> Image:
    """밝기 변화(Sobel 크기)가 기준보다 큰 화소 = 1."""
    gx = cv2.Sobel(image, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(image, cv2.CV_32F, 0, 1, ksize=3)
    return (cv2.magnitude(gx, gy) > strength).astype(np.uint8)


def find_outline(image: Image, strength: float, sharp: Image | None = None) -> Outline:
    if sharp is None:
        sharp = sharp_edges(image, strength)
    points = cv2.findNonZero(cv2.morphologyEx(sharp, cv2.MORPH_CLOSE, _CLOSE))
    if points is None:
        raise DomainError(ErrorCode.INVALID_VALUE, "경계 세기 기준을 넘는 경계가 없음. 기준을 낮추거나 초점 확인")
    (cx, cy), (w, h), angle = cv2.minAreaRect(points)
    if w < h:
        w, h, angle = h, w, angle + 90
    return cx, cy, w, h, _half_turn(angle)


def find_rim_outline(image: Image, strength: float) -> tuple[Image, Outline] | None:
    """밝은 테두리로 빈틈없이 둘러싸인 안쪽 가운데 가장 큰 직사각형을 부품 윤곽으로 낸다. 위 설명 13.

    (쓴 경계 그림, 윤곽). 닫힌 테두리가 없으면 경계 세기를 _RIM_TRIES 배율로 바꿔 다시 찾고, 끝까지 없으면 None.
    """
    least = _RIM_AREA * image.shape[0] * image.shape[1]
    for k in _RIM_TRIES:
        sharp = sharp_edges(image, strength * k)
        closed = cv2.morphologyEx(sharp, cv2.MORPH_CLOSE, _CLOSE)
        contours, tree = cv2.findContours(closed, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
        best: tuple[float, Outline] | None = None
        for contour, node in zip(contours, tree[0] if tree is not None else (), strict=False):
            if node[3] < 0:  # 바깥 경계 (구멍이 아님)
                continue
            area = float(cv2.contourArea(contour))
            (cx, cy), (w, h), angle = cv2.minAreaRect(contour)
            if area < least or area < _RIM_FILL * w * h or (best is not None and area <= best[0]):
                continue
            if w < h:
                w, h, angle = h, w, angle + 90
            best = (area, (cx, cy, w + 2 * _RIM_PAD, h + 2 * _RIM_PAD, _half_turn(angle)))
        if best is not None:
            return sharp, best[1]
    return None


def _longer_outline(
    image: Image, strength: float, found: Outline, expected_long: float
) -> tuple[Image, Outline] | None:
    """윤곽 긴 변이 기대 길이(기준 긴 변 × 짧은 변 비율)보다 3% 넘게 짧으면 경계 세기를 낮춰 다시 찾는다.

    위 설명 9. 짧지 않으면 None. (쓴 경계 그림, 윤곽): 긴 변이 기대 길이에 가장 가까운 것을 내고, 기대 안으로
    들어오면 더 낮추지 않는다.
    """
    best: tuple[float, Image, Outline] | None = None
    for k in _RETRY:
        if (best[2] if best else found)[2] >= expected_long * (1.0 - _SHORT):
            break
        lower = sharp_edges(image, strength * k)
        outline = find_outline(image, strength * k, lower)
        if best is None or abs(outline[2] - expected_long) < best[0]:
            best = (abs(outline[2] - expected_long), lower, outline)
    return None if best is None else (best[1], best[2])


def outline_view(image: Image, sharp: Image, outline: Outline) -> Image:
    """설정 확인용 그림: 입력 영상 위에 윤곽으로 본 경계(초록)와 찾은 윤곽 직사각형(빨강).

    경계 세기 기준을 바꾸면 무엇이 달라지는지 보이게 한다 (11/4: 설정을 바꿔도 화면이 같아 와닿지 않음).
    너무 낮으면 바닥·테이프까지 초록이 번지고 빨간 상자가 부품보다 커진다. 2448×2048 한 장 약 10ms.
    """
    view: Image = np.asarray(cv2.cvtColor(image, cv2.COLOR_GRAY2BGR), np.uint8)
    view[sharp > 0] = (0, 255, 0)
    cx, cy, w, h, angle = outline
    box = cv2.boxPoints(((cx, cy), (w, h), angle)).astype(np.int32)
    cv2.polylines(view, [box], True, (0, 0, 255), max(2, round(max(image.shape) / 400)), cv2.LINE_AA)
    return view


def _small(image: Image, scale: float) -> npt.NDArray[np.float32]:
    blurred = cv2.GaussianBlur(image, (5, 5), 0)
    return np.asarray(cv2.resize(blurred, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA), np.float32)


def _compare_mask(shape: tuple[int, ...], ref: Outline, border: int, scale: float) -> Image:
    """미세 맞춤과 같은 비교 자리(기준 윤곽 안쪽, border > 0이면 테두리 띠만)를 scale로 줄인 영상 위에 그린다."""
    cx, cy, w, h = (v * scale for v in ref[:4])
    inset, band = _INSET * scale, border * scale
    mask = np.zeros(shape, np.uint8)
    box = cv2.boxPoints(((cx, cy), (max(w - 2 * inset, 1), max(h - 2 * inset, 1)), ref[4]))
    cv2.fillPoly(mask, [box.astype(np.int32)], 255)
    if 0 < band and h - 2 * band > 0:
        hole = cv2.boxPoints(((cx, cy), (w - 2 * band, h - 2 * band), ref[4]))
        cv2.fillPoly(mask, [hole.astype(np.int32)], 0)
    return mask


def _wide_mask(shape: tuple[int, ...], ref: Outline, band: int, scale: float) -> Image:
    """넓게 찾기 비교 자리. 테두리 띠가 줄인 영상에서 너무 가늘어 비면 안쪽 전체로 비교한다."""
    mask = _compare_mask(shape, ref, band, scale)
    if band > 0 and not cv2.countNonZero(mask):
        mask = _compare_mask(shape, ref, 0, scale)
    return mask


def _wide_step(
    small_ref: npt.NDArray[np.float32],
    small_image: npt.NDArray[np.float32],
    mask: Image,
    scale: float,
    ref: Outline,
    found: Outline,
    tries: list[tuple[float, float]],
) -> tuple[float, float, float, float, float]:
    """(회전, 크기) 후보마다 줄인 입력을 돌려 놓고 기준 비교 자리를 둘레(_WIDE_REACH)에서 찾는다.

    (비슷한 정도, 회전, 크기, 더 옮길 x, y(원래 크기 화소)) 중 가장 비슷한 것. 위 설명 12.
    """
    x, y, bw, bh = cv2.boundingRect(cv2.findNonZero(mask))
    template, template_mask = small_ref[y : y + bh, x : x + bw], mask[y : y + bh, x : x + bw]
    height, width = small_ref.shape
    pad = max(int(_WIDE_REACH * ref[2] * scale), 1)
    x0, y0 = max(x - pad, 0), max(y - pad, 0)
    x1, y1 = min(x + bw + pad, width), min(y + bh + pad, height)
    centre = (found[0] * scale, found[1] * scale)
    move = np.array([(ref[0] - found[0]) * scale, (ref[1] - found[1]) * scale])
    best = (-2.0, tries[0][0], tries[0][1], 0.0, 0.0)
    for turn, zoom in tries:
        matrix = cv2.getRotationMatrix2D(centre, turn, zoom)
        matrix[:, 2] += move
        placed = cv2.warpAffine(small_image, matrix, (width, height))
        alike = cv2.matchTemplate(placed[y0:y1, x0:x1], template, cv2.TM_CCOEFF_NORMED, mask=template_mask)
        alike[~np.isfinite(alike)] = -2.0  # 무늬가 없는 자리(온통 같은 밝기)는 값이 안 나옴
        _, top, _, at = cv2.minMaxLoc(alike)
        if top > best[0]:
            best = (float(top), turn, zoom, (at[0] + x0 - x) / scale, (at[1] + y0 - y) / scale)
    return best


# (점수, 기준 → 입력 변환, 크기 배율, 쓴 경계 그림, 찾은 윤곽, 기준 윤곽)
_Solved = tuple[float, npt.NDArray[np.float64], float, Image, Outline, Outline]
Pyramid = tuple[tuple[npt.NDArray[np.float32], npt.NDArray[np.float32]], ...]  # 단계마다 (줄인 기준, 줄인 입력)


def wide_pyramid(image: Image, reference: Image) -> Pyramid:
    return tuple((_small(reference, stage[0]), _small(image, stage[0])) for stage in (_WIDE_FIRST, _WIDE_SECOND))


def wide_coarse(
    pyramid: Pyramid, ref: Outline, found: Outline, turn: float, zooms: tuple[float, ...], band: int = 0
) -> tuple[npt.NDArray[np.float64], float]:
    """윤곽 각도 둘레에서 회전·크기·위치를 줄인 영상으로 찾아 대강 맞춤을 만든다. (입력 → 기준 변환, 크기 배율).

    위 설명 12. 1/16 영상에서 넓게(각도 ±8°, 크기 후보 모두, 위치 ± 긴 변 25%) 찾고, 1/8 영상에서 크기 → 각도
    차례로 좁혀 다듬는다. 비교 자리는 테두리 폭 설정과 상관없이 기준 윤곽 안쪽 전체.
    band > 0이면 기준 윤곽 안쪽 전체 대신 이 폭의 테두리 띠만 비교한다 (위 설명 14 ②).
    """
    scale = _WIDE_FIRST[0]
    small_ref, small_image = pyramid[0]
    mask = _wide_mask(small_ref.shape, ref, band, scale)
    tries = [(turn + t, z) for t in _WIDE_FIRST[1] for z in zooms]
    _, turn, zoom, _, _ = _wide_step(small_ref, small_image, mask, scale, ref, found, tries)
    scale, turns, step = _WIDE_SECOND
    small_ref, small_image = pyramid[1]
    mask = _wide_mask(small_ref.shape, ref, band, scale)
    if len(zooms) > 1:
        tries = [(turn, zoom + step * k) for k in range(-_WIDE_ZOOMS, _WIDE_ZOOMS + 1)]
        _, turn, zoom, _, _ = _wide_step(small_ref, small_image, mask, scale, ref, found, tries)
    tries = [(turn + t, zoom) for t in turns]
    _, turn, zoom, dx, dy = _wide_step(small_ref, small_image, mask, scale, ref, found, tries)
    coarse = np.asarray(cv2.getRotationMatrix2D(found[:2], turn, zoom), np.float64)
    coarse[:, 2] += np.array([ref[0] - found[0] - dx, ref[1] - found[1] - dy])
    return coarse, zoom


def _scale_bounds(config: Mapping[str, ParamValue]) -> Limits:
    """크기 비율 허용 범위: 세팅 크기 비율 ± 허용 크기 변화 (11/26)."""
    change = float(config["scale_change_max"]) / 100.0
    nominal = float(config["scale_nominal"])  # 이 카메라 자리에서 정상인 크기 비율
    return Limits(nominal * (1.0 - change), nominal * (1.0 + change))


def _wide_zooms(config: Mapping[str, ParamValue]) -> tuple[float, ...]:
    """넓게 찾기 첫 단계 크기 배율 후보: 허용 크기 범위를 0.04 간격으로 (배율 = 1 ÷ 크기 비율)."""
    change = float(config["scale_change_max"]) / 100.0
    step = _WIDE_FIRST[2]
    centre = 1.0 / float(config["scale_nominal"])
    reach = centre * (1.0 / (1.0 - change) - 1.0)
    count = math.ceil(reach / step - 1e-9)
    return tuple(centre + step * k for k in range(-count, count + 1))


def _half_turn(angle: float) -> float:
    """각도를 (-90, 90]으로 (긴 변 방향은 180°마다 같음)."""
    angle = math.fmod(angle, 180.0)
    if angle > 90:
        angle -= 180
    elif angle <= -90:
        angle += 180
    return angle


def _to_3x3(m: npt.NDArray[np.float64]) -> npt.NDArray[np.float64]:
    return np.vstack([m, [0.0, 0.0, 1.0]])


def region_mask(shape: tuple[int, ...], region: PartRegion) -> Image:
    """부품 영역 − 제외 영역 = 255 (기준 영상 좌표)."""
    mask = np.zeros(shape[:2], np.uint8)
    cv2.fillPoly(mask, [np.round(np.array(region.outer)).astype(np.int32)], 255)
    for hole in region.holes:
        cv2.fillPoly(mask, [np.round(np.array(hole)).astype(np.int32)], 0)
    return mask


def _similar(zoom: float, turn: float, tx: float, ty: float) -> npt.NDArray[np.float64]:
    c, s = zoom * math.cos(turn), zoom * math.sin(turn)
    return np.array([[c, -s, tx], [s, c, ty]], np.float64)


def _then(a: npt.NDArray[np.float64], b: npt.NDArray[np.float64]) -> npt.NDArray[np.float64]:
    """p → a(b(p))."""
    return (_to_3x3(a) @ _to_3x3(b))[:2]


def region_coarse(
    image: Image, reference: Image, mask: Image, turn: float, zooms: tuple[float, ...]
) -> tuple[float, npt.NDArray[np.float64]]:
    """위 설명 15 ①: (상관 점수, 기준 → 입력 변환)."""
    x, y, w, h = cv2.boundingRect(mask)
    cx, cy = x + w / 2.0, y + h / 2.0
    k = _REGION_COARSE
    ref = np.asarray(cv2.resize(reference, None, fx=k, fy=k, interpolation=cv2.INTER_AREA), np.float32)
    img = np.asarray(cv2.resize(image, None, fx=k, fy=k, interpolation=cv2.INTER_AREA), np.float32)
    small_mask = cv2.resize(mask, (ref.shape[1], ref.shape[0]), interpolation=cv2.INTER_NEAREST)
    r = int(math.hypot(w, h) * k * max(zooms) / 2) + 2
    if 2 * r > min(img.shape[:2]):
        r = min(img.shape[:2]) // 2 - 1
    c = (cx * k, cy * k)
    best = (-2.0, 0.0, 1.0, cx, cy)
    steps = max(1, round(turn / _REGION_TURN_STEP))
    for i in range(-steps, steps + 1):
        angle = turn * i / steps
        for zoom in zooms:
            m = np.asarray(cv2.getRotationMatrix2D(c, angle, zoom), np.float64)
            m[:, 2] += np.array([r - c[0], r - c[1]])
            template = cv2.warpAffine(ref, m, (2 * r, 2 * r))
            template_mask = cv2.warpAffine(small_mask, m, (2 * r, 2 * r), flags=cv2.INTER_NEAREST)
            if not cv2.countNonZero(template_mask):
                continue
            alike = cv2.matchTemplate(img, template, cv2.TM_CCOEFF_NORMED, mask=template_mask)
            alike[~np.isfinite(alike)] = -2.0
            _, value, _, at = cv2.minMaxLoc(alike)
            if value > best[0]:
                best = (float(value), angle, zoom, (at[0] + r) / k, (at[1] + r) / k)
    value, angle, zoom, ox, oy = best
    m = _similar(zoom, math.radians(-angle), 0.0, 0.0)
    m[:, 2] = (ox - (m[0, 0] * cx + m[0, 1] * cy), oy - (m[1, 0] * cx + m[1, 1] * cy))
    return value, m


def region_refine(
    image: Image, reference: Image, mask: Image, start: npt.NDArray[np.float64]
) -> tuple[float, npt.NDArray[np.float64]]:
    """위 설명 15 ②: 시작 변환(기준 → 입력)에서 영역 안만 ECC로 다듬음. (점수, 변환). 실패하면 (0, 시작 변환)."""
    matrix = start.copy()
    score = 0.0
    for k in (0.25, 0.5):
        ref = np.asarray(cv2.resize(reference, None, fx=k, fy=k, interpolation=cv2.INTER_AREA), np.float32)
        size = (ref.shape[1], ref.shape[0])
        small_mask = cv2.resize(mask, size, interpolation=cv2.INTER_NEAREST)
        scaled = np.diag([k, k, 1.0]) @ _to_3x3(matrix) @ np.diag([1 / k, 1 / k, 1.0])
        small = np.asarray(cv2.resize(image, None, fx=k, fy=k, interpolation=cv2.INTER_AREA), np.float32)
        placed = cv2.warpAffine(small, scaled[:2], size, flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
        # 영역을 둘러싼 사각형만 잘라서 맞춤 (빠름). 잘린 좌표 → 전체 좌표로 되돌림
        x, y, w, h = cv2.boundingRect(small_mask)
        pad = 8
        x0, y0 = max(0, x - pad), max(0, y - pad)
        x1, y1 = min(size[0], x + w + pad), min(size[1], y + h + pad)
        criteria = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 60 if k < 0.5 else 20, 1e-5)
        try:
            found, step = cv2.findTransformECC(
                np.ascontiguousarray(ref[y0:y1, x0:x1]),
                np.ascontiguousarray(placed[y0:y1, x0:x1]),
                np.eye(2, 3, dtype=np.float32),
                cv2.MOTION_EUCLIDEAN,
                criteria,
                np.ascontiguousarray(small_mask[y0:y1, x0:x1]),
                5,
            )
        except cv2.error:
            return 0.0, start
        score = float(found)
        shift = np.array([[1.0, 0.0, x0], [0.0, 1.0, y0], [0.0, 0.0, 1.0]])
        fix = (shift @ _to_3x3(np.asarray(step, np.float64)) @ np.linalg.inv(shift))[:2]
        fix[:, 2] /= k
        matrix = _then(matrix, fix)
    return score, matrix


class ImageAlign:
    """입력 영상을 기준 영상 자리·각도에 맞춰 돌리고 옮긴 영상을 낸다.

    기준 영상의 윤곽은 기준 영상과 설정으로만 정해지므로 한 번 구해 기억한다 (조명 불균일 보정과 같은 방식:
    같은 영상 객체이고 잠긴 영상이며 설정도 같을 때만 재사용).
    """

    def __init__(self) -> None:
        self._cached: dict[bool, tuple[object, float, Outline]] = {}  # 부품 테두리로 잡은 것인지 → 기억한 윤곽
        # 부품 영역 (위 설명 15): (기준 영상, 영역) → 마스크, 기준 영상 → 바로 전에 맞춘 변환
        self._region: tuple[object, PartRegion, Image] | None = None
        self._last: tuple[object, npt.NDArray[np.float64]] | None = None

    spec = ToolSpec(
        "image_align",
        "영상 정렬",
        ToolCategory.LOCATE,
        "1",
        # 설정 2: 비교 테두리 폭 추가 (11/13). 설정 3: 회전 허용 범위 추가 (11/16). 설정 4: 크기 맞춤 (11/23).
        # 설정 5: 놓은 자리 보정 (11/23).
        # 설정 6: 세팅 크기 비율 (11/26, 카메라 자리가 바뀌어도 화면에서 다시 맞춤).
        # 설정 7: 윤곽만 맞으면 NG (11/27). 설정 8: 정밀 맞춤 1/2 배율 (11/29).
        # 설정 9: 넓게 찾기 (11/29). 설정 10: 정밀 맞춤 생략 점수 (12/10, 0 = 안 씀).
        # 설정 11: 부품 테두리로 윤곽 잡기 (12/10, 끔 = 예전과 같음).
        # 설정 12: 테두리 먼저 맞춤 (12/11, 끔 = 예전과 같음).
        # 설정 13: 부품 영역 회전 찾는 범위 (12/16, 부품 영역이 없으면 안 씀).
        # 예전 레시피는 불러올 때 0·180·끔·0·1·끔·끔·끔을 넣음 = 예전과 같은 동작 (storage/recipe_file.py)
        "13",
        (
            PortSpec("image", PortType.IMAGE, "입력 영상"),
            PortSpec("reference", PortType.IMAGE, "기준 영상", resource_only=True),
            PortSpec(
                "region", PortType.REGION, "부품 영역 (없으면 부품 테두리 · 윤곽)", resource_only=True, optional=True
            ),
        ),
        (PortSpec("image", PortType.IMAGE, "정렬 영상"), PortSpec("view", PortType.IMAGE, "윤곽 보기", VIEW_LEGEND)),
        (
            ParamSpec(
                "edge_strength",
                "경계 세기 기준",
                float,
                120.0,
                1.0,
                4000.0,
                Unit.UNITLESS,
                "이보다 또렷한 경계만 부품 윤곽으로 봄. 정렬이 틀어지면 올리고, 윤곽을 못 찾으면 내림",
                step=10.0,
            ),
            ParamSpec(
                "min_score",
                "최소 점수",
                float,
                0.5,
                0.0,
                1.0,
                Unit.UNITLESS,
                "맞춘 뒤 기준 영상과 닮은 정도(1이면 같음)가 이보다 낮으면 검사 불가(ERROR, 다시 찍기)",
                step=0.05,
            ),
            ParamSpec(
                "border_width",
                "비교 테두리 폭",
                int,
                0,
                0,
                2000,
                Unit.PX,
                "0이면 윤곽 안 전체를 비교. 슬롯 안처럼 부품마다 다른 곳이 있으면 윤곽 안쪽 이 폭의 테두리만 비교해 "
                "위치·각도를 맞추고 점수를 냄",
            ),
            ParamSpec(
                "max_angle",
                "회전 허용 범위",
                float,
                180.0,
                0.0,
                180.0,
                Unit.DEG,
                "부품이 기준보다 이 각도 넘게 돌아간 맞춤은 쓰지 않음. 180이면 뒤집혀 놓여도 맞춤. "
                "부품을 뒤집어 놓는 일이 없는데 앞뒤가 비슷해 거꾸로 맞춰지면 90으로. "
                "범위 안 맞춤이 없으면 점수 0(검사 불가)",
                step=5.0,
            ),
            ParamSpec(
                "match_scale",
                "크기 맞춤",
                bool,
                False,
                help="켜면 부품 윤곽 넓이로 크기도 기준에 맞춤 (카메라 높이가 조금 바뀌어 부품이 크거나 작게 찍힐 때)",
            ),
            ParamSpec(
                "outline_ng",
                "윤곽만 맞으면 NG",
                bool,
                False,
                help="크기 맞춤을 켰을 때만 씀. 켜면 부품 윤곽·크기는 맞는데 기준 영상과 무늬가 달라 "
                "정렬 점수가 모자란 사진(도포 안 된 부품 등)을 검사 불가(ERROR)가 아니라 NG로 냄. "
                "부품이 없거나 크기가 범위 밖이면 그대로 검사 불가",
            ),
            ParamSpec(
                "scale_change_max",
                "허용 크기 변화 (%)",
                float,
                10.0,
                0.5,
                50.0,
                Unit.UNITLESS,
                "크기 맞춤을 켰을 때만 씀. 부품 크기가 '세팅 크기 비율'보다 이만큼 넘게 다르면 검사 불가",
                step=0.5,
            ),
            ParamSpec(
                "scale_nominal",
                "세팅 크기 비율",
                float,
                1.0,
                0.5,
                2.0,
                Unit.UNITLESS,
                "지금 카메라 자리에서 부품이 기준 영상보다 얼마나 크게 찍히는지 (0.89 = 11% 작게). 카메라 자리가 "
                "바뀌면 정상 부품을 찍고 [지금 영상으로 카메라 세팅 맞추기]를 누르면 채워짐",
                step=0.01,
            ),
            ParamSpec(
                "place_comp_x",
                "놓은 자리 보정 가로 (%)",
                float,
                0.0,
                -20.0,
                20.0,
                Unit.UNITLESS,
                "0이면 안 함. 부품을 옆으로 옮겨 놓을수록 검사 면이 반대로 밀려 보일 때, 맞춘 영상을 "
                "'이동 X × 이 값%'만큼 더 옮김. 같은 부품을 왼·오른쪽에 놓고 찍어 잰 값을 넣음",
                step=0.01,
            ),
            ParamSpec(
                "place_comp_y",
                "놓은 자리 보정 세로 (%)",
                float,
                0.0,
                -20.0,
                20.0,
                Unit.UNITLESS,
                "가로와 같음, 위아래로 옮겨 놓을 때 ('이동 Y × 이 값%')",
                step=0.01,
            ),
            ParamSpec(
                "fine_half",
                "정밀 맞춤 1/2 배율",
                bool,
                False,
                help="켜면 미세 맞춤 마지막 단계를 원래 크기 대신 1/2 크기에서 함. 정렬이 약 절반 시간으로 빨라지고 "
                "차이는 대부분 1화소 밑. 켜기 전에 정상·불량 사진으로 판정이 같은지 확인",
            ),
            ParamSpec(
                "wide_search",
                "넓게 찾기",
                bool,
                False,
                help="켜면 대강 맞춤 때 윤곽 각도 둘레에서 회전·크기·위치를 줄인 영상으로 다시 찾음. 부품을 놓는 "
                "자리·각도가 크게 달라 윤곽 끝이 잘려 잡히고 정렬 점수가 0으로 나오는 사진이 많을 때 켬. "
                "크기는 윤곽 넓이 대신 '세팅 크기 비율' 둘레 허용 범위에서 찾음",
            ),
            ParamSpec(
                "skip_fine_score",
                "정밀 맞춤 생략 점수",
                float,
                0.0,
                0.0,
                1.0,
                Unit.UNITLESS,
                "0이면 안 씀. 미세 맞춤 첫 단계만으로 정렬 점수가 이 값 이상이면 마지막 단계(정밀 맞춤)를 하지 않음. "
                "부품이 늘 거의 같은 자리에 놓일 때 정렬이 빨라짐. 정렬 최소 점수보다 충분히 높게 넣고, "
                "켜기 전에 정상·불량 사진으로 판정이 같은지 확인",
                step=0.01,
            ),
            ParamSpec(
                "rim_outline",
                "부품 테두리로 윤곽 잡기",
                bool,
                False,
                help="켜면 밝은 테두리로 둘러싸인 부품 안쪽만 윤곽으로 잡음. 부품 뒤의 그리퍼·지그가 밝게 "
                "찍혀 윤곽에 같이 잡히고, 부품을 대 주는 자세에 따라 그 모양이 달라 정렬이 틀릴 때 켬. "
                "켜고 끌 때 정상·불량 사진으로 판정을 다시 확인",
            ),
            ParamSpec(
                "rim_first",
                "테두리 먼저 맞춤",
                bool,
                False,
                help="'부품 테두리로 윤곽 잡기'와 '넓게 찾기'를 둘 다 켰을 때만 씀. 켜면 테두리를 찾은 사진은 넓게 "
                "찾기 없이 테두리 크기로 바로 맞추고, 테두리를 못 찾은 사진은 넓게 찾기 때 테두리 띠만 비교함. "
                "기준 영상과 안쪽 무늬가 다른 면(예: 웨이브핀 설정으로 단면 검사)을 같은 설정으로 검사할 때 켬. "
                "켜고 끌 때 정상·불량 사진으로 판정을 다시 확인",
            ),
            ParamSpec(
                "region_turn",
                "부품 영역 회전 찾는 범위",
                float,
                10.0,
                0.0,
                90.0,
                Unit.DEG,
                "부품 영역이 있을 때만 씀. 기준 영상보다 이 각도까지 돌아간 부품을 찾음. 넓힐수록 다시 찾을 때 느려짐 "
                "(평소에는 바로 전 자리에서 맞추므로 영향 없음)",
                step=1.0,
            ),
        ),
    )

    def execute(
        self, inputs: Mapping[str, object], config: Mapping[str, ParamValue]
    ) -> tuple[tuple[Measurement, ...], dict[str, object]]:
        image = image_input(inputs, "image")
        reference = image_input(inputs, "reference")
        region = inputs.get("region")
        if region is not None and not isinstance(region, PartRegion):
            raise DomainError(ErrorCode.INVALID_VALUE, f"부품 영역 입력이 PartRegion이 아님 ({type(region).__name__})")
        max_angle = float(config["max_angle"])
        match_scale = bool(config["match_scale"])
        score, matrix, zoom, sharp, found, ref, warp = self._solve(image, reference, config, region)
        if region is not None:
            max_angle = float(config["region_turn"])
        cx, cy = matrix @ np.array([ref[0], ref[1], 1.0])
        h, w = image.shape
        aligned = cv2.warpAffine(image, warp, (w, h), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
        angle = math.degrees(math.atan2(matrix[1, 0], matrix[0, 0]))
        min_score = float(config["min_score"])
        size_ok = match_scale and _scale_bounds(config).contains(1.0 / zoom)
        # 위 설명 10: 윤곽·크기·회전은 맞는데 점수만 모자람 → 검사 불가가 아니라 NG
        outline_only = bool(config["outline_ng"]) and size_ok and score < min_score and abs(angle) <= max_angle + 1e-9
        measurements: tuple[Measurement, ...] = (
            Measurement("shift_x", float(cx - ref[0]), Unit.PX, label="이동 X"),
            Measurement("shift_y", float(cy - ref[1]), Unit.PX, label="이동 Y"),
            Measurement("angle", angle, Unit.DEG, label="회전"),  # 영상에서 시계 방향이 +
            # 최소 점수 밑 = 부품이 제자리에 없거나 다른 물건 → 도포를 엉뚱한 자리에서 잰 것이라 NG가 아니라
            # 검사 불가(ERROR, PLC 3 재촬영) (11/27 결정: good_008이 정렬 실패로 과검이 됐음)
            Measurement(
                "score",
                score,
                Unit.UNITLESS,
                Limits(min_score),
                valid=score >= min_score or outline_only,
                label="정렬 점수",
            ),
        )
        if match_scale:
            # 지금 부품 크기 ÷ 기준 (1.02 = 2% 크게 찍힘). 범위 밖이면 NG가 아니라 검사 불가(ERROR)
            bounds = _scale_bounds(config)
            size = 1.0 / zoom
            measurements += (
                Measurement("scale", size, Unit.UNITLESS, bounds, valid=bounds.contains(size), label="크기 비율"),
            )
        return measurements, {"image": frozen(aligned), "view": frozen(outline_view(image, sharp, found))}

    def reference_to_input(
        self, image: Image, reference: Image, config: Mapping[str, ParamValue]
    ) -> tuple[float, npt.NDArray[np.float64]]:
        """(정렬 점수, 기준 좌표 → 입력 좌표 2×3 변환). 정렬 영상 화소 p = 입력 영상의 이 변환(p) 자리.
        편집기 [이 사진을 기준으로]가 그려 둔 라인을 새 기준 사진 자리로 옮길 때 쓴다 (11/29)."""
        score, *_, warp = self._solve(image, reference, config)
        return score, warp

    def _solve(
        self, image: Image, reference: Image, config: Mapping[str, ParamValue], region: PartRegion | None = None
    ) -> tuple[float, npt.NDArray[np.float64], float, Image, Outline, Outline, npt.NDArray[np.float64]]:
        """(점수, 맞춘 변환, 배율, 쓴 경계 그림, 찾은 윤곽, 기준 윤곽, 놓은 자리 보정까지 넣은 변환)."""
        if reference.shape != image.shape:
            raise DomainError(ErrorCode.INVALID_VALUE, f"기준 영상 크기 {reference.shape} ≠ 입력 {image.shape}")
        if region is not None:
            return self._place(self._solve_region(image, reference, config, region), config)
        strength = float(config["edge_strength"])
        border = int(config["border_width"])
        max_angle = float(config["max_angle"])
        half = bool(config["fine_half"])
        wide = bool(config["wide_search"])
        skip = float(config["skip_fine_score"])
        rim = bool(config["rim_outline"])
        rim_first = bool(config["rim_first"])
        match_scale = bool(config["match_scale"])
        min_score = float(config["min_score"])
        zooms: tuple[float, ...] = ()
        if wide:  # 위 설명 12: 크기는 윤곽 넓이 대신 '세팅 크기 비율' 둘레 허용 범위에서 찾는다
            zooms = _wide_zooms(config) if match_scale else (1.0,)

        def best(
            ref: Outline, outlines: list[tuple[Image, Outline]], zooms: tuple[float, ...] = zooms, band: int = 0
        ) -> _Solved:
            # 윤곽이 여럿이면 다 맞춰 보고 정렬 점수가 높은 쪽을 쓴다
            tried = []
            for edges, outline in outlines:
                # 크기 맞춤: 지금 윤곽 넓이를 기준 넓이에 맞추는 배율 (끄면 1 = 예전과 같음)
                zoom = math.sqrt(ref[2] * ref[3] / (outline[2] * outline[3])) if match_scale else 1.0
                score, matrix, zoom = self._match(
                    image, reference, ref, outline, zoom, border, max_angle, half, zooms, min_score, skip, band
                )
                tried.append((score, matrix, zoom, edges, outline, ref))
            return max(tried, key=lambda t: t[0])

        def good(s: _Solved | None) -> bool:
            return (
                s is not None and s[0] >= min_score and (not match_scale or _scale_bounds(config).contains(1.0 / s[2]))
            )

        solved: _Solved | None = None
        sharp: Image | None = None
        if rim:
            # 위 설명 13: ① 부품 테두리로 먼저 맞춘다 ② 테두리를 못 찾았거나 점수·크기가 기준 밖이면 기준 테두리
            # 자리 근처의 경계만으로 다시 맞춘다 ③ 그래도 기준 밖이면 예전 윤곽(사진 전체)으로도 맞춰 점수가 높은 쪽
            rim_ref = self._reference_outline(reference, strength, True)
            part = find_rim_outline(image, strength)
            if part is not None:
                # 위 설명 14 ①: 테두리 먼저 맞춤을 켜면 넓게 찾기 없이 윤곽 넓이로 크기를 정해 바로 미세 맞춤
                solved = best(rim_ref, [part], () if rim_first else zooms)
            if not good(solved):
                sharp = sharp_edges(image, strength)
                cx, cy, w, h, angle = rim_ref
                box = cv2.boxPoints(((cx, cy), (w + 2 * _RIM_NEAR, h + 2 * _RIM_NEAR), angle))
                mask = np.zeros(image.shape, np.uint8)
                cv2.fillPoly(mask, [box.astype(np.int32)], 1)
                near_edges = sharp * mask
                if cv2.countNonZero(near_edges):
                    # 위 설명 14 ②: 테두리 먼저 맞춤을 켜면 넓게 찾기가 안쪽 전체 대신 테두리 띠만 비교
                    band = border if rim_first and zooms else 0
                    near = best(rim_ref, [(sharp, find_outline(image, strength, near_edges))], zooms, band)
                    if solved is None or near[0] > solved[0]:
                        solved = near
        if not good(solved):
            ref = self._reference_outline(reference, strength)
            if sharp is None:
                sharp = sharp_edges(image, strength)
            found = find_outline(image, strength, sharp)
            outlines = [(sharp, found)]
            if match_scale and not wide:  # 크기를 맞출 때만 (짧은 윤곽은 배율을 틀리게 만듦). 위 설명 9
                longer = _longer_outline(image, strength, found, ref[2] * found[3] / ref[3])
                if longer is not None:
                    outlines.append(longer)
            # (11/27: 다시 찾은 윤곽이 늘 낫지는 않음 — 긴 변 −3.7%로 잘 맞던 good_023이 다시 찾으면 0.648 → 0.613·NG)
            whole = best(ref, outlines)
            if solved is None or whole[0] > solved[0]:
                solved = whole
        assert solved is not None  # rim을 끄면 ③이 꼭 돌고, 켜면 ①~③ 중 하나는 답을 냄
        return self._place(solved, config)

    @staticmethod
    def _place(
        solved: _Solved, config: Mapping[str, ParamValue]
    ) -> tuple[float, npt.NDArray[np.float64], float, Image, Outline, Outline, npt.NDArray[np.float64]]:
        score, matrix, zoom, sharp, found, ref = solved
        # 기준 윤곽 중심이 입력 영상 어디로 갔는지 = 부품이 옮겨진 양
        cx, cy = matrix @ np.array([ref[0], ref[1], 1.0])
        # 놓은 자리 보정: 맞춘 영상 내용을 (이동 × 비율)만큼 더 옮긴다 = 결과 좌표 p가 입력의 matrix(p − t)를 봄
        comp = (
            np.array([float(config["place_comp_x"]) * (cx - ref[0]), float(config["place_comp_y"]) * (cy - ref[1])])
            / 100.0
        )
        warp = matrix.copy()
        warp[:, 2] -= matrix[:, :2] @ comp
        return score, matrix, zoom, sharp, found, ref, warp

    def _solve_region(
        self, image: Image, reference: Image, config: Mapping[str, ParamValue], region: PartRegion
    ) -> _Solved:
        """위 설명 15. 바로 전 자리에서 미세 맞춤 → 점수가 낮으면 넓게 찾기부터."""
        if self._region is None or self._region[0] is not reference or self._region[1] != region:
            if not region.fits_in(reference.shape[1], reference.shape[0]):
                raise DomainError(ErrorCode.INVALID_VALUE, "부품 영역이 기준 영상 밖으로 나감")
            mask = region_mask(reference.shape, region)
            if cv2.countNonZero(mask) < _MIN_SIDE * _MIN_SIDE:
                raise DomainError(ErrorCode.INVALID_VALUE, "부품 영역이 너무 작음 (제외 영역을 빼고 남은 넓이)")
            self._region = (reference, region, mask)
            self._last = None
        mask = self._region[2]
        score, matrix = 0.0, np.eye(2, 3)
        if self._last is not None and self._last[0] is reference:
            score, matrix = region_refine(image, reference, mask, self._last[1])
        if score < _REGION_KEEP:
            if bool(config["match_scale"]):
                low, high = _scale_bounds(config).lower, _scale_bounds(config).upper
                assert low is not None and high is not None
                n = max(1, math.ceil((high - low) / _REGION_ZOOM_STEP))
                zooms = tuple(low + (high - low) * i / n for i in range(n + 1))
            else:
                zooms = (1.0,)
            _, start = region_coarse(image, reference, mask, float(config["region_turn"]), zooms)
            score, matrix = region_refine(image, reference, mask, start)
        if score >= float(config["min_score"]):
            self._last = (reference, matrix)
        zoom = math.hypot(matrix[0, 0], matrix[1, 0])
        outer = np.array(region.outer, np.float32)
        (cx, cy), (w, h), angle = cv2.minAreaRect(outer)
        if w < h:
            w, h, angle = h, w, angle + 90
        ref: Outline = (cx, cy, w, h, _half_turn(angle))
        placed = (np.c_[outer, np.ones(len(outer))] @ matrix.T).astype(np.float32)
        (fx, fy), (fw, fh), fa = cv2.minAreaRect(placed)
        if fw < fh:
            fw, fh, fa = fh, fw, fa + 90
        found: Outline = (fx, fy, fw, fh, _half_turn(fa))
        sharp = sharp_edges(image, float(config["edge_strength"]))
        return score, matrix, 1.0 / zoom, sharp, found, ref

    def _match(
        self,
        image: Image,
        reference: Image,
        ref: Outline,
        found: Outline,
        zoom: float,
        border: int,
        max_angle: float,
        half: bool = False,
        zooms: tuple[float, ...] = (),
        min_score: float = 0.0,
        skip: float = 0.0,
        wide_band: int = 0,
    ) -> tuple[float, npt.NDArray[np.float64], float]:
        """찾은 윤곽으로 대강 맞춘 뒤 미세 맞춤. (정렬 점수, 기준 좌표 → 입력 좌표 변환, 쓴 크기 배율).

        zooms가 있으면 넓게 찾기(위 설명 12): 윤곽 각도 둘레에서 회전·크기·위치를 다시 찾아 대강 맞춤을 바꾼다.
        wide_band > 0이면 넓게 찾기가 이 폭의 테두리 띠만 비교한다 (위 설명 14 ②).
        """
        h, w = image.shape
        coarses = []
        for flip in (0.0, 180.0):
            coarse = np.asarray(cv2.getRotationMatrix2D(found[:2], found[4] - ref[4] + flip, zoom), np.float64)
            coarse[:, 2] += np.array([ref[0] - found[0], ref[1] - found[1]])
            back = np.linalg.inv(_to_3x3(coarse))
            coarses.append((abs(math.degrees(math.atan2(back[1, 0], back[0, 0]))), flip, coarse))
        # 위 설명 11 ①: 미세 맞춤으로도 범위 안에 못 들어올 후보는 맞춰 보지 않는다. 다 빠지면 덜 돈 쪽 하나만
        kept = [c for c in coarses if c[0] <= max_angle + _SKIP_TURN]
        if not kept:
            kept = [min(coarses, key=lambda c: c[0])]
        # 대강 맞춤: 입력 좌표 → 기준 좌표 (윤곽 중심 기준으로 돌린 뒤 중심을 옮김).
        # 직사각형 윤곽은 180° 뒤집어도 같아 두 방향을 다 맞춰 보고 점수가 높은 쪽을 쓴다
        # (11/11 뒤집어 놓은 시안 사진이 거꾸로 맞춰져 점수가 약 0.17 낮게 나와 0.48로 NG)
        # 회전 허용 범위를 넘는 후보는 버린다. 둘 다 넘으면 덜 돈 쪽 영상을 내되 점수 0 (검사 불가)
        best: tuple[float, npt.NDArray[np.float64], float] | None = None
        nearest: tuple[float, npt.NDArray[np.float64], float] | None = None
        pyramid = wide_pyramid(image, reference) if zooms else ()
        for _, flip, coarse in kept:
            used = zoom
            if zooms:
                coarse, used = wide_coarse(pyramid, ref, found, found[4] - ref[4] + flip, zooms, wide_band)
            warped: Image = np.asarray(cv2.warpAffine(image, coarse, (w, h)), np.uint8)
            fine, score = self._refine(reference, warped, ref, border, half, skip)
            if zooms and border > 0:
                # 넓게 찾기는 이미 몇 화소 안으로 맞춘 것이다. 테두리 띠만 본 미세 맞춤이 실패하거나 점수가 최소 점수
                # 밑이거나 멀리 끌고 가면 (놓인 각도에 따라 밝게 보이는 테두리 선이 달라짐) 윤곽 안 전체로 다시
                # 다듬어 점수가 높은 쪽을 쓴다. 위 설명 12
                dx, dy = fine @ np.array([ref[0], ref[1], 1.0]) - np.array(ref[:2])
                drifted = math.hypot(dx, dy) > _WIDE_DRIFT * ref[2]
                if score < min_score or drifted:
                    whole, whole_score = self._refine(reference, warped, ref, 0, half, skip)
                    if drifted or whole_score > score:
                        fine, score = whole, whole_score
            candidate = (np.linalg.inv(_to_3x3(coarse)) @ _to_3x3(fine))[:2]  # 기준 좌표 → 입력 좌표
            turn = abs(math.degrees(math.atan2(candidate[1, 0], candidate[0, 0])))
            if nearest is None or turn < nearest[0]:
                nearest = (turn, candidate, used)
            if turn > max_angle + 1e-9:
                continue
            if best is None or score > best[0] + _FLIP_GAIN:
                best = (score, candidate, used)
        assert nearest is not None
        return best if best is not None else (0.0, nearest[1], nearest[2])

    def _reference_outline(self, reference: Image, strength: float, rim: bool = False) -> Outline:
        cached = self._cached.get(rim)
        if cached is not None and cached[0] is reference and cached[1] == strength:
            return cached[2]
        if rim:
            part = find_rim_outline(reference, strength)
            if part is None:
                raise DomainError(
                    ErrorCode.INVALID_VALUE,
                    "기준 영상에서 닫힌 부품 테두리를 못 찾음. '부품 테두리로 윤곽 잡기'를 끄거나 경계 세기 기준 조정",
                )
            outline = part[1]
        else:
            outline = find_outline(reference, strength)
        if outline[3] < _MIN_SIDE:
            raise DomainError(
                ErrorCode.INVALID_VALUE,
                f"기준 영상 윤곽이 너무 작음 ({outline[2]:.0f}×{outline[3]:.0f}화소). 경계 세기 기준이 너무 높음",
            )
        if reference.flags.writeable:
            self._cached.pop(rim, None)
        else:
            self._cached[rim] = (reference, strength, outline)
        return outline

    @staticmethod
    def _refine(
        reference: Image, warped: Image, ref: Outline, border: int = 0, half: bool = False, skip: float = 0.0
    ) -> tuple[npt.NDArray[np.float64], float]:
        """대강 맞춘 영상을 기준 윤곽 안쪽에서 ECC로 다듬는다. (기준 좌표 → 대강 맞춘 영상 좌표 변환, 점수).

        border > 0이면 윤곽 안쪽 border 화소 폭의 테두리 띠만 비교한다 (가운데는 뺌).
        half면 둘째 단계를 원래 크기 대신 1/2 크기에서 한다 (위 설명 11 ②).
        skip > 0이면 첫 단계 뒤 점수가 skip 이상일 때 둘째 단계를 하지 않는다 (위 설명 11 ④).
        """
        cx, cy, w, h, angle = ref
        inner = np.zeros(reference.shape, np.uint8)
        box = cv2.boxPoints(((cx, cy), (max(w - 2 * _INSET, 1), max(h - 2 * _INSET, 1)), angle))
        cv2.fillPoly(inner, [box.astype(np.int32)], 255)
        if 0 < border and h - 2 * border > 0:  # 폭이 짧은 변 절반 이상이면 가운데가 없음 = 전체 비교
            hole = cv2.boxPoints(((cx, cy), (w - 2 * border, h - 2 * border), angle))
            cv2.fillPoly(inner, [hole.astype(np.int32)], 0)
        x, y, bw, bh = cv2.boundingRect(cv2.findNonZero(inner))
        x0, y0 = max(x - _MARGIN, 0), max(y - _MARGIN, 0)
        x1, y1 = min(x + bw + _MARGIN, reference.shape[1]), min(y + bh + _MARGIN, reference.shape[0])
        crop = (slice(y0, y1), slice(x0, x1))
        ref_f = cv2.GaussianBlur(reference, (5, 5), 0)[crop].astype(np.float32)
        img_f = cv2.GaussianBlur(warped, (5, 5), 0)[crop].astype(np.float32)
        mask = inner[crop]
        s = _PYRAMID
        small = [cv2.resize(a, None, fx=s, fy=s, interpolation=cv2.INTER_AREA) for a in (ref_f, img_f)]
        small_mask = cv2.resize(mask, None, fx=s, fy=s, interpolation=cv2.INTER_NEAREST)
        try:
            _, first = cv2.findTransformECC(
                small[0], small[1], np.eye(2, 3, dtype=np.float32), cv2.MOTION_EUCLIDEAN, _ECC_CRITERIA, small_mask, 1
            )
            warp = np.asarray(first, np.float32)
            fine_scale = _HALF if half else 1.0
            warp[:, 2] = warp[:, 2] / s * fine_scale
            fine_ref, fine_img, fine_mask = ref_f, img_f, mask
            if half:
                fine_ref = np.asarray(
                    cv2.resize(ref_f, None, fx=_HALF, fy=_HALF, interpolation=cv2.INTER_AREA), np.float32
                )
                fine_img = np.asarray(
                    cv2.resize(img_f, None, fx=_HALF, fy=_HALF, interpolation=cv2.INTER_AREA), np.float32
                )
                fine_mask = np.asarray(
                    cv2.resize(mask, None, fx=_HALF, fy=_HALF, interpolation=cv2.INTER_NEAREST), np.uint8
                )
            score = -1.0
            if skip > 0.0:
                size = (fine_ref.shape[1], fine_ref.shape[0])
                placed = cv2.warpAffine(fine_img, warp, size, flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
                score = float(cv2.computeECC(fine_ref, placed, fine_mask))
            if score < skip or skip <= 0.0:
                score, final = cv2.findTransformECC(
                    fine_ref, fine_img, warp, cv2.MOTION_EUCLIDEAN, _FINE_CRITERIA, fine_mask, 1
                )
                warp = np.asarray(final, np.float32)
            warp[:, 2] = warp[:, 2] / fine_scale
        except cv2.error:
            # 기준과 너무 달라 맞출 수 없음 (다른 물건·잘못 잡힌 윤곽) = 못 찾음 → 점수 0으로 NG.
            # 오류로 멈추면 결과 영상이 없어 '윤곽 보기'로 원인을 볼 수 없다 (11/4: 경계 세기 40에서 확인)
            return np.hstack([np.eye(2), np.zeros((2, 1))]), 0.0
        # 자른 범위 좌표 → 전체 좌표
        rot = warp[:, :2].astype(np.float64)
        offset = np.array([x0, y0], np.float64)
        full = np.hstack([rot, (warp[:, 2] + offset - rot @ offset)[:, None]])
        return full, float(score)
