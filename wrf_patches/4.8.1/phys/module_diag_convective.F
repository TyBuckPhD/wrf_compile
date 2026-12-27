!WRF:MODEL_LAYER:PHYSICS
#if (EM_CORE == 1) && (DA_CORE != 1) && (WRFPLUS != 1)
MODULE module_diag_convective
   USE, INTRINSIC :: iso_fortran_env, ONLY: real64
   USE, INTRINSIC :: ieee_arithmetic, ONLY: ieee_is_finite, ieee_value, ieee_quiet_nan
   USE module_model_constants, ONLY: g, p1000mb, rcp, r_d, r_v
   IMPLICIT NONE
   PRIVATE
   PUBLIC :: convective_column, parcel_levels, initialize_parcel_lookup, regional_storm_outlook

   PUBLIC :: storm_evidence, storm_support_limits, storm_winds, classify_storm

   INTEGER, PARAMETER :: dp = real64
   REAL, PARAMETER :: missing = -9999.0
   INTEGER, PARAMETER :: missing_storm_risk = -1
   REAL(dp), PARAMETER :: freezing = 273.15_dp, ml_depth = 10000._dp, mu_depth = 30000._dp
   REAL(dp), PARAMETER :: charge_warm = freezing-10._dp, charge_cold = freezing-30._dp
   REAL(dp), PARAMETER :: max_logp_step = 0.02_dp
   ! Liquid-water saturation (Ambaum 2020, Eq. 13). Use the same constants
   ! throughout the lapse calculation, saturation adjustment and virtual temperature.
   REAL(dp), PARAMETER :: dry_gas = 287.04749097718457_dp, vapor_gas = 461.52311572606084_dp
   REAL(dp), PARAMETER :: dry_cp = 1004.6662184201462_dp, vapor_cp = 1860.078011865639_dp
   REAL(dp), PARAMETER :: liquid_cp = 4219.4_dp, triple_t = 273.16_dp, latent_heat = 2500840._dp
   REAL(dp), PARAMETER :: epsilon = dry_gas/vapor_gas, heat_diff = liquid_cp-vapor_cp, kappa = dry_gas/dry_cp

   REAL(dp), PARAMETER :: table_logp0 = LOG(110000._dp), table_dlogp = 0.002_dp
   REAL(dp), PARAMETER :: table_temp0 = 230._dp, table_dtemp = 0.125_dp
   INTEGER, PARAMETER :: table_hi = CEILING((table_logp0-LOG(3000._dp))/table_dlogp)
   INTEGER, PARAMETER :: table_curves = 1 + NINT((350._dp-table_temp0)/table_dtemp)
   ! Add a small temperature margin to the outer, warmer bracket to cover
   ! numerical trajectory and table storage errors when screening a parcel.
   REAL(dp), PARAMETER :: table_margin = 0.002_dp
   REAL, ALLOCATABLE, SAVE :: table_t(:,:), table_tv(:,:)
   LOGICAL, SAVE :: table_attempted = .FALSE.

   TYPE parcel_levels
      ! Heights above model terrain (m) and pressures (hPa).
      REAL :: lcl_z = missing, lfc_z = missing, el_z = missing
      REAL :: lcl_p = missing, lfc_p = missing, el_p = missing
   END TYPE parcel_levels

   INTEGER, PARAMETER :: source_ml = 1, source_sb = 2, source_native = 3
   TYPE, PUBLIC :: risk_result
      INTEGER :: level = missing_storm_risk, source = -1, base = -1, top = -1
      REAL :: source_p = missing, cape = missing, cin = missing, mixed = missing, shear = missing
   END TYPE risk_result

   TYPE parcel_result
      REAL(dp) :: cape = 0._dp, cin = 0._dp, mixed = 0._dp
      REAL(dp) :: work = 0._dp, reachable_cape = 0._dp, reachable_mixed = 0._dp
      LOGICAL :: blocked = .FALSE.
      TYPE(parcel_levels) :: levels
   END TYPE parcel_result

CONTAINS

   SUBROUTINE convective_column(n, p, theta, qv, z, mlcape, mlcin, mucape, mucin, mu_cape_mixed_phase, k_index, &
                               ml_levels, mu_levels, mu_source_p, sbcape, sbcin, storm_shear, storm_risk, attribution)
      INTEGER, INTENT(IN) :: n
      REAL, INTENT(IN) :: p(0:n), theta(0:n), qv(0:n), z(0:n)
      REAL, INTENT(OUT) :: mlcape, mlcin, mucape, mucin, mu_cape_mixed_phase, k_index
      TYPE(parcel_levels), OPTIONAL, INTENT(OUT) :: ml_levels, mu_levels
      REAL, OPTIONAL, INTENT(OUT) :: mu_source_p, sbcape, sbcin
      REAL, OPTIONAL, INTENT(IN) :: storm_shear
      INTEGER, OPTIONAL, INTENT(OUT) :: storm_risk
      TYPE(risk_result), OPTIONAL, INTENT(OUT) :: attribution
      TYPE(risk_result) :: risk
      REAL(dp) :: logp(0:n), t(0:n), q(0:n), h(0:n), top, width, fraction, ml_theta, ml_qv, shear
      REAL :: t850, t700, t500, td850, td700, unused_dewpoint
      TYPE(parcel_result) :: sb, ml, mu
      INTEGER :: k, mu_start, final_source

      mlcape = missing
      mlcin = missing
      mucape = missing
      mucin = missing
      mu_cape_mixed_phase = missing
      k_index = missing
      IF (PRESENT(mu_source_p)) mu_source_p = missing
      IF (PRESENT(sbcape)) sbcape = missing
      IF (PRESENT(sbcin)) sbcin = missing
      IF (PRESENT(storm_risk)) storm_risk = missing_storm_risk
      IF (n < 2) RETURN
      IF (.NOT. ALL(ieee_is_finite(p)) .OR. .NOT. ALL(ieee_is_finite(theta)) .OR. &
          .NOT. ALL(ieee_is_finite(qv)) .OR. .NOT. ALL(ieee_is_finite(z))) RETURN
      IF (ANY(p <= 0.) .OR. ANY(p(1:n) >= p(0:n-1)) .OR. ANY(z(1:n) <= z(0:n-1))) RETURN
      IF (p(0)-p(n) < mu_depth) RETURN
      logp = LOG(REAL(p,dp))
      t = REAL(theta,dp)*(REAL(p,dp)/p1000mb)**REAL(rcp,dp)
      q = REAL(qv,dp)
      h = REAL(z,dp)-z(0)
      IF (ANY(t < 130._dp) .OR. ANY(t > 350._dp) .OR. ANY(q < 0._dp) .OR. ANY(q > 0.10_dp)) RETURN

      ! Pressure-weighted means of dry theta and water-vapor mixing ratio over 100 hPa.
      ml_theta = 0._dp
      ml_qv = 0._dp
      DO k = 1,n
         top = MAX(REAL(p(k),dp), p(0)-ml_depth)
         width = p(k-1)-top
         fraction = width/(REAL(p(k-1),dp)-p(k))
         ml_theta = ml_theta + width*(theta(k-1) + 0.5_dp*fraction*(REAL(theta(k),dp)-theta(k-1)))
         ml_qv = ml_qv + width*(q(k-1) + 0.5_dp*fraction*(q(k)-q(k-1)))
         IF (top <= p(0)-ml_depth) EXIT
      END DO
      CALL lift_parcel(n, logp, t, q, h, 0, (ml_theta/ml_depth)*(REAL(p(0),dp)/p1000mb)**REAL(rcp,dp), &
                       ml_qv/ml_depth, ml)

      ! Reuse the exact surface lift in the MU search.
      CALL lift_parcel(n, logp, t, q, h, 0, t(0), q(0), sb)
      final_source = COUNT(REAL(p(0),dp)-p <= mu_depth)-1
      shear = 0._dp
      IF (PRESENT(storm_shear) .AND. (PRESENT(storm_risk) .OR. PRESENT(attribution))) THEN
         IF (ieee_is_finite(storm_shear) .AND. storm_shear >= 0.) THEN
            shear = REAL(storm_shear,dp)
            risk%level = 0
            risk%source = 0
            risk%shear = storm_shear
            CALL score_parcel(ml, shear, source_ml, p(0), risk)
            CALL score_parcel(sb, shear, source_sb, p(0), risk)
         END IF
      END IF
      CALL most_unstable_parcel(n, logp, t, q, h, final_source, sb, mu_start, mu, shear, risk)
      IF (PRESENT(storm_risk)) storm_risk = risk%level
      IF (PRESENT(attribution)) attribution = risk
      IF (PRESENT(sbcape)) sbcape = REAL(sb%cape)
      IF (PRESENT(sbcin)) sbcin = REAL(sb%cin)
      mlcape = REAL(ml%cape)
      mlcin = REAL(ml%cin)
      mucape = REAL(mu%cape)
      mucin = REAL(mu%cin)
      mu_cape_mixed_phase = REAL(mu%mixed)
      IF (PRESENT(ml_levels)) ml_levels = ml%levels
      IF (PRESENT(mu_levels)) mu_levels = mu%levels
      IF (PRESENT(mu_source_p)) mu_source_p = p(mu_start)/100.

      IF (p(0) >= 85000. .AND. p(n) <= 50000.) THEN
         CALL pressure_level(n, p, REAL(t), qv, 85000., t850, td850)
         CALL pressure_level(n, p, REAL(t), qv, 70000., t700, td700)
         CALL pressure_level(n, p, REAL(t), qv, 50000., t500, unused_dewpoint)
         k_index = (t850-t500) + (td850-REAL(freezing)) - (t700-td700)
      END IF
   END SUBROUTINE convective_column

   PURE SUBROUTINE score_parcel(parcel, shear, source, pressure, risk)
      TYPE(parcel_result), INTENT(IN) :: parcel
      REAL(dp), INTENT(IN) :: shear
      INTEGER, INTENT(IN) :: source
      REAL, INTENT(IN) :: pressure
      TYPE(risk_result), INTENT(INOUT) :: risk
      INTEGER :: level

      IF (parcel%levels%lfc_z == missing) RETURN
      level = storm_risk_from_energy(parcel%reachable_cape, parcel%reachable_mixed, parcel%cin, shear)
      IF (level <= risk%level) RETURN  ! Keep the first parcel to reach each tier.
      risk%level = level
      risk%source = source
      risk%source_p = pressure/100.
      risk%cape = REAL(parcel%reachable_cape)
      risk%cin = REAL(parcel%cin)
      risk%mixed = REAL(parcel%reachable_mixed)
   END SUBROUTINE score_parcel

   PURE INTEGER FUNCTION storm_risk_from_energy(cape, mixed_cape, cin, shear) RESULT(risk)
      REAL(dp), INTENT(IN) :: cape, mixed_cape, cin, shear
      REAL(dp) :: total, mixed, buoyancy_score, initiation_score, severity

      risk = 0
      total = MAX(0._dp, MIN(1._dp, (cape-100._dp)/800._dp))
      mixed = MAX(0._dp, MIN(1._dp, (mixed_cape-5._dp)/95._dp))
      buoyancy_score = SQRT(total*mixed)
      IF (buoyancy_score < 0.20_dp) RETURN
      risk = 1
      initiation_score = buoyancy_score*EXP(-ABS(cin)/75._dp)
      IF (initiation_score < 0.50_dp) RETURN
      risk = 2
      severity = shear*SQRT(cape)*SQRT(2._dp)
      IF (initiation_score >= 0.65_dp .AND. mixed_cape >= 150._dp .AND. severity >= 1000._dp) risk = 3
   END FUNCTION storm_risk_from_energy

   PURE REAL(dp) FUNCTION saturation_ratio(p, t) RESULT(r)
      REAL(dp), INTENT(IN) :: p, t
      REAL(dp) :: es, latent_t
      latent_t = latent_heat-heat_diff*(t-triple_t)
      es = 611.2_dp*(triple_t/t)**(heat_diff/vapor_gas)*EXP((latent_heat/triple_t-latent_t/t)/vapor_gas)
      r = epsilon*es/(p-es)
   END FUNCTION saturation_ratio

   PURE REAL(dp) FUNCTION virtual_temp(t, r) RESULT(tv)
      REAL(dp), INTENT(IN) :: t, r
      tv = t*(1._dp+r/epsilon)/(1._dp+r)
   END FUNCTION virtual_temp

   PURE REAL(dp) FUNCTION moist_slope(logp, t) RESULT(dtdlogp)
      REAL(dp), INTENT(IN) :: logp, t
      REAL(dp) :: r
      r = saturation_ratio(EXP(logp),t)
      ! Liquid pseudoadiabatic lapse equation. Condensate falls out immediately.
      dtdlogp = (dry_gas*t+latent_heat*r)/(dry_cp+latent_heat**2*epsilon*r/(dry_gas*t*t))
   END FUNCTION moist_slope

   PURE REAL(dp) FUNCTION saturated_step(logp, t, delta) RESULT(next_t)
      REAL(dp), INTENT(IN) :: logp, t, delta
      REAL(dp) :: k1, k2, k3, k4
      k1 = moist_slope(logp,t)
      k2 = moist_slope(logp+0.5_dp*delta,t+0.5_dp*delta*k1)
      k3 = moist_slope(logp+0.5_dp*delta,t+0.5_dp*delta*k2)
      k4 = moist_slope(logp+delta,t+delta*k3)
      next_t = t + (delta/6._dp)*(k1+2._dp*(k2+k3)+k4)
   END FUNCTION saturated_step

   SUBROUTINE initialize_parcel_lookup()
      REAL(dp) :: temp, lp
      INTEGER :: j, k, status

      !$OMP CRITICAL (convective_parcel_table)
      IF (.NOT. table_attempted) THEN
         table_attempted = .TRUE.
         ALLOCATE(table_t(table_curves,0:table_hi), table_tv(0:table_hi,table_curves), STAT=status)
         IF (status == 0) THEN
            ! Initial temperature at a common reference pressure identifies a
            ! member of the family of liquid-water pseudoadiabatic trajectories.
            DO j = 1,table_curves
               temp = table_temp0 + (j-1)*table_dtemp
               DO k = 0,table_hi
                  lp = table_logp0-k*table_dlogp
                  table_t(j,k) = REAL(temp)
                  table_tv(k,j) = REAL(virtual_temp(temp,saturation_ratio(EXP(lp),temp)))
                  IF (k < table_hi) temp = saturated_step(lp,temp,-table_dlogp)
               END DO
            END DO
         ELSE
            IF (ALLOCATED(table_t)) DEALLOCATE(table_t)
            IF (ALLOCATED(table_tv)) DEALLOCATE(table_tv)
         END IF
      END IF
      !$OMP END CRITICAL (convective_parcel_table)
   END SUBROUTINE initialize_parcel_lookup

   SUBROUTINE most_unstable_parcel(n, logp, t, q, h, final_source, surface, start, best, shear, risk)
      INTEGER, INTENT(IN) :: n, final_source
      REAL(dp), INTENT(IN) :: logp(0:n), t(0:n), q(0:n), h(0:n)
      TYPE(parcel_result), INTENT(IN) :: surface
      INTEGER, INTENT(OUT) :: start
      TYPE(parcel_result), INTENT(OUT) :: best
      REAL(dp), INTENT(IN) :: shear
      TYPE(risk_result), INTENT(INOUT) :: risk
      TYPE(parcel_result) :: candidate
      REAL(dp) :: estimate(final_source), upper(final_source)
      INTEGER :: k, first, launch, inflow(0:final_source)
      LOGICAL :: score_risk

      ! All native launch levels in the lowest 300 hPa enter the search.
      ! The table supplies a ranking and a warmer envelope for each trajectory.
      ! CAPE bounds reachable work and its mixed-phase contribution.
      start = 0
      best = surface
      IF (final_source == 0) RETURN
      first = 1
      upper = HUGE(1._dp)
      IF (ALLOCATED(table_t) .AND. logp(0) <= table_logp0 .AND. &
          logp(n) >= table_logp0-table_hi*table_dlogp) THEN
         DO k = 1,final_source
            CALL screen_parcel(n, logp, t, q, h, k, estimate(k), upper(k))
         END DO
         first = MAXLOC(estimate, DIM=1)
      END IF
      inflow = -1
      inflow(0) = MERGE(1,0,inflow_parcel(surface))
      WHERE (upper < 100._dp) inflow(1:) = 0
      DO launch = 1,final_source
         k = launch
         IF (launch == 1) k = first
         IF (launch == first .AND. first /= 1) k = 1
         score_risk = risk%level /= missing_storm_risk .AND. risk%level < 3
         IF (score_risk) score_risk = storm_risk_from_energy(upper(k), upper(k), 0._dp, shear) > risk%level
         IF (.NOT. score_risk) THEN
            IF (upper(k) < best%cape) CYCLE
            IF (upper(k) == best%cape .AND. k >= start) CYCLE
         END IF
         CALL lift_parcel(n, logp, t, q, h, k, t(k), q(k), candidate)
         inflow(k) = MERGE(1,0,inflow_parcel(candidate))
         IF (score_risk) CALL score_parcel(candidate, shear, source_native, REAL(EXP(logp(k))), risk)
         IF (candidate%cape > best%cape .OR. (candidate%cape == best%cape .AND. k < start)) THEN
            best = candidate
            start = k
         END IF
      END DO
      IF (risk%level >= 0) CALL effective_layer(n,logp,t,q,h,inflow,risk%base,risk%top)
   END SUBROUTINE most_unstable_parcel

   SUBROUTINE screen_parcel(n, logp, t, q, h, start, cape, upper)
      INTEGER, INTENT(IN) :: n, start
      REAL(dp), INTENT(IN) :: logp(0:n), t(0:n), q(0:n), h(0:n)
      REAL(dp), INTENT(OUT) :: cape, upper
      REAL(dp) :: water, lcl, lcl_t, lp0, lp1, z0, z1, b0, b1, hi_b0, hi_b1, tv_env
      REAL(dp) :: weight, dx, step, fraction, weight_p, low_tv, high_tv, position
      INTEGER :: k, low_curve, high_curve, upper_curve, mid, slot

      cape = 0._dp
      upper = 0._dp
      CALL parcel_lcl(logp(start),logp(n),t(start),q(start),water,lcl)
      IF (lcl == missing) RETURN
      lcl_t = t(start)*EXP(kappa*(lcl-logp(start)))
      position = (table_logp0-lcl)/table_dlogp
      slot = MIN(INT(position),table_hi-1)
      weight_p = position-slot
      IF (lcl_t < temp_at_lcl(1) .OR. lcl_t > temp_at_lcl(table_curves)) THEN
         ! Put an out-of-table parcel on the exact shortlist.
         upper = HUGE(1._dp)
         RETURN
      END IF
      low_curve = 1
      high_curve = table_curves
      DO WHILE (high_curve-low_curve > 1)
         mid = (low_curve+high_curve)/2
         IF (temp_at_lcl(mid) < lcl_t) THEN
            low_curve = mid
         ELSE
            high_curve = mid
         END IF
      END DO
      weight = (lcl_t-temp_at_lcl(low_curve))/(temp_at_lcl(high_curve)-temp_at_lcl(low_curve))

      ! The warmer curve must exceed LCL temperature even at the lower
      ! pressure of the enclosing table interval. Scalar moist trajectories
      ! preserve their ordering above LCL.
      upper_curve = high_curve
      DO WHILE (REAL(table_t(upper_curve,slot+1),dp) < lcl_t+table_margin)
         IF (upper_curve == table_curves) THEN
            upper = HUGE(1._dp)
            RETURN
         END IF
         upper_curve = upper_curve+1
      END DO

      ! Begin at the same explicit LCL and use the same saturated quadrature
      ! nodes as the full lift. CIN and level diagnostics come from RK4 only.
      k = start+1
      DO WHILE (logp(k) > lcl .AND. k < n)
         k = k+1
      END DO
      fraction = (lcl-logp(k-1))/(logp(k)-logp(k-1))
      lp0 = lcl
      z0 = h(k-1)+fraction*(h(k)-h(k-1))
      tv_env = virtual_temp(t(k-1)+fraction*(t(k)-t(k-1)), q(k-1)+fraction*(q(k)-q(k-1)))
      b0 = g*(virtual_temp(lcl_t,water)/tv_env-1._dp)
      hi_b0 = b0
      DO k = k,n
         dx = logp(k)-logp(k-1)
         step = dx/CEILING(-dx/max_logp_step)
         DO WHILE (lp0-logp(k) > 1.e-10_dp)
            lp1 = MAX(logp(k),lp0+step)
            fraction = (lp1-logp(k-1))/dx
            z1 = h(k-1)+fraction*(h(k)-h(k-1))
            tv_env = virtual_temp(t(k-1)+fraction*(t(k)-t(k-1)), q(k-1)+fraction*(q(k)-q(k-1)))
            position = (table_logp0-lp1)/table_dlogp
            slot = MIN(INT(position),table_hi-1)
            weight_p = position-slot
            low_tv = virtual_at_pressure(low_curve)
            high_tv = virtual_at_pressure(high_curve)
            b1 = g*((low_tv+weight*(high_tv-low_tv))/tv_env-1._dp)
            ! Saturated virtual temperature cools along these trajectories.
            ! The warmer of the two pressure nodes bounds interpolation here.
            hi_b1 = g*((MAX(REAL(table_tv(slot,upper_curve),dp),REAL(table_tv(slot+1,upper_curve),dp)) &
                        +table_margin)/tv_env-1._dp)
            cape = cape + positive_energy(b0,b1,z1-z0)
            upper = upper + positive_energy(hi_b0,hi_b1,z1-z0)
            lp0 = lp1
            z0 = z1
            b0 = b1
            hi_b0 = hi_b1
         END DO
      END DO

   CONTAINS

      REAL(dp) FUNCTION temp_at_lcl(curve) RESULT(value)
         INTEGER, INTENT(IN) :: curve
         value = table_t(curve,slot)+weight_p*(REAL(table_t(curve,slot+1),dp)-table_t(curve,slot))
      END FUNCTION temp_at_lcl

      REAL(dp) FUNCTION virtual_at_pressure(curve) RESULT(value)
         INTEGER, INTENT(IN) :: curve
         value = table_tv(slot,curve)+weight_p*(REAL(table_tv(slot+1,curve),dp)-table_tv(slot,curve))
      END FUNCTION virtual_at_pressure
   END SUBROUTINE screen_parcel

   PURE REAL(dp) FUNCTION positive_energy(b0,b1,dz) RESULT(energy)
      REAL(dp), INTENT(IN) :: b0,b1,dz
      energy = 0._dp
      IF (MIN(b0,b1) >= 0._dp) THEN
         energy = 0.5_dp*dz*(b0+b1)
      ELSE IF (MAX(b0,b1) > 0._dp) THEN
         energy = 0.5_dp*dz*MAX(b0,b1)**2/ABS(b1-b0)
      END IF
   END FUNCTION positive_energy

   PURE SUBROUTINE parcel_lcl(start_logp,top_logp,start_t,start_q,water,lcl)
      REAL(dp), INTENT(IN) :: start_logp,top_logp,start_t,start_q
      REAL(dp), INTENT(OUT) :: water,lcl
      REAL(dp) :: sat_source
      sat_source = saturation_ratio(EXP(start_logp),start_t)
      water = MIN(start_q,sat_source)
      lcl = start_logp
      IF (water < sat_source) lcl = find_lcl(start_logp,top_logp,start_t,water)
   END SUBROUTINE parcel_lcl

   PURE REAL(dp) FUNCTION find_lcl(bottom, top, start_t, r) RESULT(lcl_logp)
      REAL(dp), INTENT(IN) :: bottom, top, start_t, r
      REAL(dp) :: low, high, mid
      INTEGER :: step
      lcl_logp = REAL(missing,dp)
      IF (saturation_ratio(EXP(top),start_t*EXP(kappa*(top-bottom))) > r) RETURN
      low = top
      high = bottom
      ! Solve rs(Tdry(p),p) = r, using the same dry adiabat as the lift.
      DO step = 1,34
         mid = 0.5_dp*(low+high)
         IF (saturation_ratio(EXP(mid),start_t*EXP(kappa*(mid-bottom))) > r) THEN
            high = mid
         ELSE
            low = mid
         END IF
      END DO
      lcl_logp = 0.5_dp*(low+high)
   END FUNCTION find_lcl

   SUBROUTINE lift_parcel(n, logp, t, q, h, start, start_t, start_q, result, check_inflow)
      LOGICAL, OPTIONAL, INTENT(IN) :: check_inflow
      INTEGER, INTENT(IN) :: n, start
      REAL(dp), INTENT(IN) :: logp(0:n), t(0:n), q(0:n), h(0:n), start_t, start_q
      TYPE(parcel_result), INTENT(OUT) :: result
      REAL(dp) :: water, lcl, lp0, lp1, z0, z1, te0, te1, tp0, tp1, qp, b0, b1, dx, fraction, step
      INTEGER :: k
      LOGICAL :: moist, screen_only

      screen_only = .FALSE.
      IF (PRESENT(check_inflow)) screen_only = check_inflow

      CALL parcel_lcl(logp(start),logp(n),start_t,start_q,water,lcl)
      IF (lcl == missing) THEN
         result%cin = missing
         RETURN
      END IF
      result%levels%lcl_p = REAL(EXP(lcl)/100._dp)
      IF (lcl == logp(start)) result%levels%lcl_z = REAL(h(start))
      lp0 = logp(start)
      z0 = h(start)
      te0 = t(start)
      tp0 = start_t
      b0 = g*(virtual_temp(start_t,water)/virtual_temp(t(start),q(start))-1._dp)

      DO k = start+1,n
         dx = logp(k)-logp(k-1)
         step = dx/CEILING(-dx/max_logp_step)
         DO WHILE (lp0-logp(k) > 1.e-10_dp)
            moist = lp0 <= lcl
            lp1 = MAX(logp(k),lp0+step)
            IF (.NOT. moist) lp1 = MAX(lp1,lcl)
            fraction = (lp1-logp(k-1))/dx
            z1 = h(k-1) + fraction*(h(k)-h(k-1))
            te1 = t(k-1) + fraction*(t(k)-t(k-1))
            IF (moist) THEN
               tp1 = saturated_step(lp0,tp0,lp1-lp0)
               qp = saturation_ratio(EXP(lp1),tp1)
            ELSE
               tp1 = start_t*EXP(kappa*(lp1-logp(start)))
               qp = water
               IF (lp1 == lcl) result%levels%lcl_z = REAL(z1)
            END IF
            b1 = g*(virtual_temp(tp1,qp)/virtual_temp(te1,q(k-1)+fraction*(q(k)-q(k-1)))-1._dp)
            CALL integrate_segment(lp0,lp1,z0,z1,b0,b1,te0,te1,moist,result)
            IF (screen_only) THEN
               IF (result%cin <= -250._dp .OR. result%cape >= 100._dp) RETURN
            END IF
            lp0 = lp1
            z0 = z1
            te0 = te1
            tp0 = tp1
            b0 = b1
         END DO
      END DO
      IF (result%levels%lfc_z == missing) result%cin = missing
   END SUBROUTINE lift_parcel

   SUBROUTINE integrate_segment(lp0,lp1,z0,z1,b0,b1,t0,t1,moist,result)
      REAL(dp), INTENT(IN) :: lp0,lp1,z0,z1,b0,b1,t0,t1
      LOGICAL, INTENT(IN) :: moist
      TYPE(parcel_result), INTENT(INOUT) :: result
      REAL(dp) :: left, right, root, dz, dt, a, b, positive, mixed, below, above
      LOGICAL :: first_lfc

      dz = z1-z0
      left = 0._dp
      right = 1._dp
      IF (b0 <= 0._dp .AND. b1 <= 0._dp) THEN
         right = 0._dp
      ELSE IF (b0 < 0._dp .OR. b1 < 0._dp) THEN
         root = -b0/(b1-b0)
         IF (b0 < 0._dp) left = root
         IF (b1 < 0._dp) right = root
      END IF
      first_lfc = result%levels%lfc_z == missing
      IF (first_lfc) THEN
         ! Retain only negative work below the first saturated positive lobe.
         result%cin = result%cin + layer_energy(b0,b1,dz,0._dp,left)
         IF (.NOT. moist .OR. right <= left) THEN
            result%cin = result%cin + layer_energy(b0,b1,dz,right,1._dp)
            RETURN
         END IF
         result%levels%lfc_z = REAL(z0 + left*dz)
         result%levels%lfc_p = REAL(EXP(lp0 + left*(lp1-lp0))/100._dp)
      END IF
      IF (.NOT. moist) RETURN

      positive = layer_energy(b0,b1,dz,left,right)
      mixed = 0._dp
      dt = t1-t0
      IF (ABS(dt) < 1.e-10_dp) THEN
         IF (t1 >= charge_cold .AND. t1 <= charge_warm) mixed = positive
      ELSE
         a = (charge_cold-t0)/dt
         b = (charge_warm-t0)/dt
         mixed = layer_energy(b0,b1,dz,MAX(left,MIN(a,b)),MIN(right,MAX(a,b)))
      END IF

      ! Spend kinetic energy in stable layers before crediting the next buoyant layer.
      IF (.NOT. result%blocked) THEN
         below = 0._dp
         IF (.NOT. first_lfc) below = layer_energy(b0,b1,dz,0._dp,left)
         above = layer_energy(b0,b1,dz,right,1._dp)
         result%work = result%work + below
         IF (result%work >= 0._dp) THEN
            result%work = result%work + positive
            result%reachable_cape = MAX(result%reachable_cape,result%work)
            result%reachable_mixed = result%reachable_mixed + mixed
            result%work = result%work + above
         END IF
         result%blocked = result%work < 0._dp
      END IF
      IF (right <= left) RETURN

      ! Add positive work in all buoyant layers. The highest resolved
      ! downward crossing is the EL. An open lobe at model top has no EL.
      result%cape = result%cape + positive
      result%mixed = result%mixed + mixed
      result%levels%el_z = missing
      result%levels%el_p = missing
      IF (b1 <= 0._dp) THEN
         result%levels%el_z = REAL(z0 + right*dz)
         result%levels%el_p = REAL(EXP(lp0 + right*(lp1-lp0))/100._dp)
      END IF
   END SUBROUTINE integrate_segment

   PURE REAL(dp) FUNCTION layer_energy(b0,b1,dz,a,b)
      REAL(dp), INTENT(IN) :: b0,b1,dz,a,b
      layer_energy = MAX(0._dp,b-a)*dz*(b0+0.5_dp*(a+b)*(b1-b0))
   END FUNCTION layer_energy

   SUBROUTINE pressure_level(n, p, t, qv, p_out, t_out, td_out)
      INTEGER, INTENT(IN) :: n
      REAL, INTENT(IN) :: p(0:n), t(0:n), qv(0:n), p_out
      REAL, INTENT(OUT) :: t_out, td_out
      REAL :: fraction, q, vapor, log_vapor
      INTEGER :: k
      DO k = 1,n
         IF (p(k) > p_out) CYCLE
         fraction = LOG(p(k-1)/p_out)/LOG(p(k-1)/p(k))
         t_out = t(k-1) + fraction*(t(k)-t(k-1))
         q = MAX(1.e-9, qv(k-1) + fraction*(qv(k)-qv(k-1)))
         vapor = p_out*q/(r_d/r_v+q)
         log_vapor = LOG(vapor/612.2)
         td_out = REAL(freezing) + (REAL(freezing)-29.66)*log_vapor/(17.67-log_vapor)
         RETURN
      END DO
      t_out = missing
      td_out = missing
   END SUBROUTINE pressure_level
   PURE LOGICAL FUNCTION inflow_parcel(parcel)
      TYPE(parcel_result), INTENT(IN) :: parcel
      inflow_parcel = parcel%cape >= 100._dp .AND. parcel%cin > -250._dp
   END FUNCTION inflow_parcel

   SUBROUTINE effective_layer(n, logp, t, q, h, status, base, top)
      INTEGER, INTENT(IN) :: n, status(0:)
      REAL(dp), INTENT(IN) :: logp(0:n), t(0:n), q(0:n), h(0:n)
      INTEGER, INTENT(OUT) :: base, top
      TYPE(parcel_result) :: parcel
      INTEGER :: k, known
      LOGICAL :: qualifies

      base = -1
      top = -1
      DO k = 0,n-1
         ! Find the base in the lowest 300 hPa, then follow the layer to its first gap.
         IF (k > UBOUND(status,1) .AND. base < 0) EXIT
         known = -1
         IF (k <= UBOUND(status,1)) known = status(k)
         IF (known < 0) THEN
            CALL lift_parcel(n,logp,t,q,h,k,t(k),q(k),parcel,check_inflow=.TRUE.)
            qualifies = inflow_parcel(parcel)
         ELSE
            qualifies = known == 1
         END IF
         IF (qualifies) THEN
            IF (base < 0) base = k
            top = k
         ELSE IF (base >= 0) THEN
            EXIT
         END IF
      END DO
   END SUBROUTINE effective_layer

   PURE SUBROUTINE storm_winds(z, u, v, latitude, base, top, el, motion_u, motion_v, shear, srh)
      REAL, INTENT(IN) :: z(0:), u(0:), v(0:), latitude, el
      INTEGER, INTENT(IN) :: base, top
      REAL, INTENT(OUT) :: motion_u, motion_v, shear, srh
      REAL :: mean(2), delta(2), motion(2), fraction, mid, wind(2), speed
      INTEGER :: k

      motion_u = missing
      motion_v = missing
      shear = missing
      srh = missing
      IF (.NOT. ALL(ieee_is_finite(z)) .OR. .NOT. ALL(ieee_is_finite(u)) .OR. .NOT. ALL(ieee_is_finite(v))) RETURN
      IF (z(UBOUND(z,1)) < 6000. .OR. ANY(z(1:) <= z(:UBOUND(z,1)-1))) RETURN
      mean = mean_wind(0.,6000.)
      delta = mean_wind(5500.,6000.) - mean_wind(0.,500.)
      speed = NORM2(delta)
      motion = mean
      ! Cyclonic deviation is left of shear south of the equator.
      IF (speed > 1.e-3) motion = mean + SIGN(7.5,latitude)*[delta(2),-delta(1)]/speed
      motion_u = motion(1)
      motion_v = motion(2)
      IF (base < 0 .OR. top < base .OR. top > UBOUND(z,1)) RETURN

      srh = 0.
      DO k = base+1,top
         srh = srh + (u(k)-motion_u)*(v(k-1)-motion_v) - (v(k)-motion_v)*(u(k-1)-motion_u)
      END DO
      IF (el <= z(base)) RETURN
      mid = 0.5*(z(base)+el)
      DO k = base+1,UBOUND(z,1)
         IF (z(k) < mid) CYCLE
         fraction = (mid-z(k-1))/(z(k)-z(k-1))
         wind = [u(k-1),v(k-1)] + fraction*[u(k)-u(k-1),v(k)-v(k-1)]
         shear = NORM2(wind-[u(base),v(base)])
         EXIT
      END DO

   CONTAINS
      PURE FUNCTION mean_wind(bottom, upper) RESULT(average)
         REAL, INTENT(IN) :: bottom, upper
         REAL :: average(2), a, b, f
         INTEGER :: layer

         average = 0.
         DO layer = 1,UBOUND(z,1)
            IF (z(layer-1) >= upper) EXIT
            a = MAX(bottom,z(layer-1))
            b = MIN(upper,z(layer))
            IF (b <= a) CYCLE
            f = (0.5*(a+b)-z(layer-1))/(z(layer)-z(layer-1))
            average = average + (b-a)*([u(layer-1),v(layer-1)] + &
                                       f*[u(layer)-u(layer-1),v(layer)-v(layer-1)])
         END DO
         average = average/(upper-bottom)
      END FUNCTION mean_wind
   END SUBROUTINE storm_winds

   PURE SUBROUTINE classify_storm(cape, mixed, cin, shear, srh, latitude, support, initiation, intensity, tier, conditional)
      REAL, INTENT(IN) :: cape, mixed, cin, shear, srh, latitude, support
      INTEGER, INTENT(OUT) :: initiation, intensity, tier, conditional
      REAL :: cyclonic
      INTEGER, PARAMETER :: matrix(0:3,1:3) = RESHAPE([0,1,1,2, 0,1,2,2, 0,2,3,3],[4,3])

      initiation = 0
      intensity = 0
      tier = 0
      conditional = 0
      IF (cape < 100. .OR. mixed < 5. .OR. cin <= -250.) RETURN
      initiation = 1
      IF (cin >= -15. .AND. cape >= 1000. .AND. mixed >= 100.) initiation = 2
      IF (support >= 1.5 .AND. cin >= -75.) initiation = 2
      IF (support >= 2.5 .AND. cin >= -125.) initiation = 2
      IF (support >= 2.5 .AND. cin >= -50.) initiation = 3

      cyclonic = 0.
      IF (srh /= missing) cyclonic = SIGN(1.,latitude)*srh
      intensity = 1
      IF (cape >= 500. .AND. shear >= 12.) THEN
         IF (mixed >= 50. .OR. (mixed >= 30. .AND. support >= 2.5)) intensity = 2
      END IF
      IF (cape >= 1000. .AND. mixed >= 125. .AND. shear >= 18. .AND. cyclonic >= 100.) intensity = 3
      tier = matrix(initiation,intensity)
      conditional = MERGE(1,0,initiation == 1 .AND. intensity == 3)
   END SUBROUTINE classify_storm

   PURE ELEMENTAL INTEGER FUNCTION storm_evidence(convergence, composite, cold_echo, rain) RESULT(level)
      REAL, INTENT(IN) :: convergence, composite, cold_echo, rain
      REAL, PARAMETER :: lift = 2.5e-4, rain_mm = 1.0

      level = 1
      IF (ieee_is_finite(convergence)) THEN
         IF (convergence >= lift) level = 2
      END IF
      IF (.NOT. ieee_is_finite(composite)) RETURN
      IF (composite < 30.) RETURN
      IF (ieee_is_finite(rain)) THEN
         IF (rain >= rain_mm) level = 2
      END IF
      IF (.NOT. ieee_is_finite(cold_echo)) RETURN
      IF (cold_echo >= 15.) level = 2
      IF (composite >= 35. .AND. cold_echo >= 30.) level = 3
   END FUNCTION storm_evidence

   SUBROUTINE storm_support_limits(evidence, dx, dy, limit)
      INTEGER, INTENT(IN) :: evidence(:,:)
      REAL, INTENT(IN) :: dx, dy
      REAL, INTENT(OUT) :: limit(:,:)
      REAL, PARAMETER :: radius(2:3) = [15000.,24000.], taper = 12000.
      INTEGER :: nx, ny, i, j, x, y, rx, ry, level
      REAL :: distance, ceiling_score

      nx = SIZE(evidence,1)
      ny = SIZE(evidence,2)
      limit = 1.
      ! Exclude the lateral boundary from the sources, but allow nearby evidence to reach it.
      DO j = 2,ny-1
         DO i = 2,nx-1
            level = evidence(i,j)
            IF (level < 2) CYCLE
            ! Cross the category contour at its radius, then lose one tier per 12 km.
            rx = INT((radius(level)+(level-1.5)*taper)/dx)
            ry = INT((radius(level)+(level-1.5)*taper)/dy)
            DO y = MAX(1,j-ry),MIN(ny,j+ry)
               DO x = MAX(1,i-rx),MIN(nx,i+rx)
                  distance = SQRT(((x-i)*dx)**2 + ((y-j)*dy)**2)
                  ceiling_score = level-0.5 + (radius(level)-distance)/taper
                  limit(x,y) = MAX(limit(x,y),MIN(REAL(level),ceiling_score))
               END DO
            END DO
         END DO
      END DO
   END SUBROUTINE storm_support_limits

   SUBROUTINE regional_storm_outlook(risk, refl, cache, score, dx, dy, seconds, refresh, unsupported_count, conditional, flag)
      INTEGER, INTENT(IN) :: risk(:,:), seconds
      REAL, INTENT(IN) :: refl(:,:), dx, dy
      INTEGER, INTENT(INOUT) :: cache(:,:)
      REAL, INTENT(OUT) :: score(:,:)
      LOGICAL, INTENT(IN) :: refresh
      INTEGER, INTENT(OUT) :: unsupported_count
      INTEGER, INTENT(IN) :: conditional(:,:)
      INTEGER, INTENT(OUT) :: flag(:,:)
      REAL :: fraction(SIZE(risk,1),SIZE(risk,2)), current_flag(SIZE(risk,1),SIZE(risk,2))
      REAL, PARAMETER :: sigma_m = 30000.0/SQRT(8.0*LOG(2.0))
      REAL, PARAMETER :: radar_radius_m = 9000.0, radar_threshold = 30.0, min_weight_fraction = 0.5
      INTEGER, PARAMETER :: max_age = 3600
      REAL :: sample(SIZE(risk,1),SIZE(risk,2)), weight(SIZE(risk,1),SIZE(risk,2))
      REAL :: required_weight(SIZE(risk,1),SIZE(risk,2)), current_weight(SIZE(risk,1),SIZE(risk,2)), radius_sq
      LOGICAL :: contaminated(SIZE(risk,1),SIZE(risk,2)), supported(SIZE(risk,1),SIZE(risk,2))
      LOGICAL :: valid(SIZE(risk,1),SIZE(risk,2))
      INTEGER :: i, j, nx, ny, ry, row, target_time, rx(-INT(radar_radius_m/dy):INT(radar_radius_m/dy))

      nx = SIZE(risk,1)
      ny = SIZE(risk,2)
      valid = risk >= 0 .AND. risk <= 3
      IF (seconds == 0) cache = 0
      IF (refresh .AND. seconds > 0) THEN
         contaminated = .TRUE.
         WHERE (ieee_is_finite(refl)) contaminated = refl >= radar_threshold
         ry = UBOUND(rx,1)
         DO row = -ry,ry
            radius_sq = radar_radius_m**2-(row*dy)**2
            rx(row) = MIN(nx-1,INT(SQRT(MAX(0.0,radius_sq))/dx))
         END DO
         DO j = 1,ny
            DO i = 1,nx
               IF (.NOT. valid(i,j)) CYCLE
               DO row = MAX(-ry,1-j),MIN(ry,ny-j)
                  IF (ANY(contaminated(MAX(1,i-rx(row)):MIN(nx,i+rx(row)),j+row))) EXIT
               END DO
               IF (row > MIN(ry,ny-j)) cache(i,j) = 8*(seconds+1)+4*conditional(i,j)+risk(i,j)
            END DO
         END DO
      END IF
      target_time = MAX(0,seconds-max_age)
      WHERE (cache/8-1 < target_time .OR. cache/8-1 > seconds) cache = 0

      sample = REAL(MOD(cache,4))
      fraction = REAL(MOD(cache/4,2))
      CALL gaussian_xy(fraction, sigma_m/dx, sigma_m/dy)
      weight = MERGE(1.0,0.0,cache > 0)
      required_weight = 1.0
      CALL gaussian_xy(sample, sigma_m/dx, sigma_m/dy)
      CALL gaussian_xy(weight, sigma_m/dx, sigma_m/dy)
      CALL gaussian_xy(required_weight, sigma_m/dx, sigma_m/dy)
      required_weight = min_weight_fraction*required_weight

      IF (ANY(weight < required_weight) .AND. ANY(valid)) THEN
         score = REAL(MERGE(risk,0,valid))
         current_weight = MERGE(1.0,0.0,valid)
         current_flag = MERGE(1.0,0.0,valid .AND. conditional == 1)
         CALL gaussian_xy(current_flag, sigma_m/dx, sigma_m/dy)
         CALL gaussian_xy(score, sigma_m/dx, sigma_m/dy)
         CALL gaussian_xy(current_weight, sigma_m/dx, sigma_m/dy)
         WHERE (weight < required_weight .AND. current_weight >= required_weight)
            sample = sample + (required_weight-weight)*score/MAX(current_weight,TINY(1.0))
            fraction = fraction + (required_weight-weight)*current_flag/MAX(current_weight,TINY(1.0))
            weight = required_weight
         END WHERE
      END IF

      supported = weight >= required_weight
      unsupported_count = COUNT(.NOT. supported)
      WHERE (supported)
         score = MAX(0.0,MIN(3.0,sample/MAX(weight,TINY(1.0))))
         flag = MERGE(1,0,score >= 1.5 .AND. score < 2.5 .AND. fraction >= 0.5*weight)
      ELSEWHERE
         flag = -1
         score = ieee_value(0.0, ieee_quiet_nan)
      END WHERE
   END SUBROUTINE regional_storm_outlook

   SUBROUTINE gaussian_xy(field, sigma_x, sigma_y)
      REAL, INTENT(INOUT) :: field(:,:)
      REAL, INTENT(IN) :: sigma_x, sigma_y
      INTEGER :: nx, ny, rx, ry, i, j, n
      REAL :: scratch(SIZE(field,1),SIZE(field,2))
      REAL :: wx(-NINT(4*sigma_x):NINT(4*sigma_x)), wy(-NINT(4*sigma_y):NINT(4*sigma_y))

      nx = SIZE(field,1)
      ny = SIZE(field,2)
      rx = UBOUND(wx,1)
      ry = UBOUND(wy,1)
      wx = [(EXP(-0.5*(REAL(n)/sigma_x)**2), n=-rx,rx)]
      wy = [(EXP(-0.5*(REAL(n)/sigma_y)**2), n=-ry,ry)]
      wx = wx/SUM(wx)
      wy = wy/SUM(wy)
      scratch = 0.0
      DO j = 1,ny
         DO i = 1,nx
            DO n = MAX(-rx,1-i),MIN(rx,nx-i)
               scratch(i,j) = scratch(i,j)+wx(n)*field(i+n,j)
            END DO
         END DO
      END DO
      field = 0.0
      DO j = 1,ny
         DO n = MAX(-ry,1-j),MIN(ry,ny-j)
            field(:,j) = field(:,j)+wy(n)*scratch(:,j+n)
         END DO
      END DO
   END SUBROUTINE gaussian_xy

END MODULE module_diag_convective

SUBROUTINE update_domain_precip(grid, cu_physics, mp_physics)
   USE module_domain, ONLY: domain, get_ijk_from_grid
   IMPLICIT NONE
   TYPE(domain), INTENT(INOUT) :: grid
   INTEGER, INTENT(IN) :: cu_physics, mp_physics
   INTEGER :: ids, ide, jds, jde, kds, kde, ims, ime, jms, jme, kms, kme, ips, ipe, jps, jpe, kps, kpe
   INTEGER :: steps, slot, i, j
   REAL :: amount

   steps = CEILING(3600./grid%dt)
   IF (grid%precip_dt /= grid%dt .OR. grid%itimestep == 1) grid%precip_steps = 0
   grid%precip_dt = grid%dt
   IF (steps > SIZE(grid%precip_ring,2)) THEN
      grid%precip_steps = 0
      RETURN
   END IF
   slot = MOD(grid%precip_steps,steps)+1
   CALL get_ijk_from_grid(grid, ids, ide, jds, jde, kds, kde, ims, ime, jms, jme, kms, kme, &
                         ips, ipe, jps, jpe, kps, kpe)
   DO j = jps,MIN(jpe,jde-1)
      DO i = ips,MIN(ipe,ide-1)
         amount = 0.
         IF (mp_physics /= 0) amount = grid%rainncv(i,j)
         IF (cu_physics /= 0) amount = amount + grid%pratec(i,j)*grid%dt
         grid%precip_ring(i,slot,j) = amount
      END DO
   END DO
   grid%precip_steps = grid%precip_steps + 1
END SUBROUTINE update_domain_precip

SUBROUTINE sample_domain_convective(grid, use_theta_m, write_convection, write_storm_risk, use_radar)
   USE module_domain, ONLY: domain, get_ijk_from_grid
   USE module_model_constants, ONLY: g, p1000mb, rcp, r_d, rvovrd, t0
   USE module_state_description, ONLY: PARAM_FIRST_SCALAR, P_QV
   USE module_diag_convective, ONLY: convective_column, parcel_levels, initialize_parcel_lookup, risk_result, storm_winds
   USE, INTRINSIC :: ieee_arithmetic, ONLY: ieee_value, ieee_quiet_nan
#ifdef DM_PARALLEL
   USE module_dm, ONLY: local_communicator, mytask, ntasks, ntasks_x, ntasks_y
   USE module_comm_dm, ONLY: halo_em_c_sub
#endif
   IMPLICIT NONE

   TYPE(domain), INTENT(INOUT) :: grid
   INTEGER, INTENT(IN) :: use_theta_m
   LOGICAL, INTENT(IN) :: write_convection, write_storm_risk, use_radar
   INTEGER :: ids, ide, jds, jde, kds, kde, ims, ime, jms, jme, kms, kme, ips, ipe, jps, jpe, kps, kpe
   INTEGER :: i, j, steps, oldest
   REAL :: missing, excess
   INTERFACE
      SUBROUTINE apply_domain_storm_support(grid, use_convection, use_radar)
         USE module_domain, ONLY: domain
         TYPE(domain), INTENT(INOUT) :: grid
         LOGICAL, INTENT(IN) :: use_convection, use_radar
      END SUBROUTINE apply_domain_storm_support
   END INTERFACE

   CALL initialize_parcel_lookup()
   CALL get_ijk_from_grid(grid, ids, ide, jds, jde, kds, kde, ims, ime, jms, jme, kms, kme, &
                         ips, ipe, jps, jpe, kps, kpe)
#ifdef DM_PARALLEL
#     include "HALO_EM_C.inc"
#endif
   missing = ieee_value(0., ieee_quiet_nan)
   IF (write_convection) THEN
      steps = CEILING(3600./grid%dt)
      grid%precip_1h = missing
      IF (grid%precip_dt == grid%dt .AND. grid%precip_steps >= steps .AND. steps <= SIZE(grid%precip_ring,2)) THEN
         oldest = MOD(grid%precip_steps,steps)+1
         excess = REAL(steps)-3600./grid%dt
         DO j = jps,MIN(jpe,jde-1)
            DO i = ips,MIN(ipe,ide-1)
               grid%precip_1h(i,j) = SUM(grid%precip_ring(i,1:steps,j)) - excess*grid%precip_ring(i,oldest,j)
            END DO
         END DO
      END IF
   END IF
   DO j = jps,MIN(jpe,jde-1)
      DO i = ips,MIN(ipe,ide-1)
         CALL sample_column(i, j, kps, MIN(kpe,kde)-1)
      END DO
   END DO

   IF (write_storm_risk) CALL apply_domain_storm_support(grid,write_convection,use_radar)

CONTAINS
   SUBROUTINE sample_column(i, j, lower, upper)
      INTEGER, INTENT(IN) :: i, j, lower, upper
      REAL :: p(0:upper-lower+1), theta(0:upper-lower+1), qv(0:upper-lower+1), z(0:upper-lower+1)
      REAL :: lower_phi, upper_phi, shear
      REAL :: u(0:upper-lower+1), v(0:upper-lower+1)
      TYPE(parcel_levels) :: ml, mu
      REAL :: sbcape, sbcin, mlcape, mlcin, mucape, mucin, mu_mixed, k_index, mu_source_p
      INTEGER :: k, level
      TYPE(risk_result) :: risk
      lower_phi = grid%ph_2(i,lower,j) + grid%phb(i,lower,j)
      z(0) = lower_phi/g
      DO k = lower,upper
         level = k-lower+1
         upper_phi = grid%ph_2(i,k+1,j) + grid%phb(i,k+1,j)
         z(level) = 0.5*(lower_phi+upper_phi)/g
         lower_phi = upper_phi
         p(level) = grid%p(i,k,j) + grid%pb(i,k,j)
         theta(level) = grid%t_2(i,k,j) + t0
         qv(level) = 0.0
         IF (P_QV >= PARAM_FIRST_SCALAR) qv(level) = MAX(0.0,grid%moist(i,k,j,P_QV))
         ! ARW can integrate moist theta. Parcel thermodynamics use dry theta.
         IF (use_theta_m == 1) theta(level) = theta(level)/(1.0+rvovrd*qv(level))
      END DO
      ! Extrapolate dry theta and mixing ratio from the first mass level.
      ! If PSFC is stale after feedback, use hydrostatic extrapolation for this layer.
      p(0) = grid%psfc(i,j)
      IF (p(0) <= p(1)) p(0) = p(1)*(1.0 + g*(z(1)-z(0))/(r_d*theta(1)*(p(1)/p1000mb)**rcp))
      theta(0) = theta(1)
      qv(0) = qv(1)
      shear = -1.0
      IF (write_storm_risk) shear = bulk_shear_6km(i, j, lower, upper, z)
      CALL convective_column(upper-lower+1, p, theta, qv, z, mlcape, mlcin, mucape, mucin, mu_mixed, k_index, &
                             ml, mu, mu_source_p, sbcape, sbcin, shear, attribution=risk)
      IF (write_storm_risk) THEN
         u(0) = grid%u10(i,j)
         v(0) = grid%v10(i,j)
         u(1:) = 0.5*(grid%u_2(i,lower:upper,j)+grid%u_2(i+1,lower:upper,j))
         v(1:) = 0.5*(grid%v_2(i,lower:upper,j)+grid%v_2(i,lower:upper,j+1))
         CALL storm_winds(z-z(0),u,v,grid%xlat(i,j),risk%base,risk%top,mu%el_z, &
                          grid%bunkers_u(i,j),grid%bunkers_v(i,j),grid%effective_shear(i,j),grid%effective_srh(i,j))
         grid%effective_base(i,j) = -9999.
         grid%effective_top(i,j) = -9999.
         IF (risk%base >= 0) THEN
            grid%effective_base(i,j) = z(risk%base)-z(0)
            grid%effective_top(i,j) = z(risk%top)-z(0)
         END IF
         grid%storm_risk_level(i,j) = risk%level
         grid%risk_parcel(i,j) = risk%source
         grid%risk_source_p(i,j) = risk%source_p
         grid%risk_cape(i,j) = risk%cape
         grid%risk_cin(i,j) = risk%cin
         grid%risk_cape_mixed(i,j) = risk%mixed
         grid%risk_shear_6km(i,j) = risk%shear
      END IF
      IF (.NOT. write_convection) RETURN
      grid%conv_1km(i,j) = low_level_convergence(i,j,lower,upper,z(0))
      grid%mlcape(i,j) = mlcape
      grid%mlcin(i,j) = mlcin
      grid%mucape(i,j) = mucape
      grid%mucin(i,j) = mucin
      grid%mu_cape_mixed_phase(i,j) = mu_mixed
      grid%k_index(i,j) = k_index
      grid%sbcape(i,j) = sbcape
      grid%sbcin(i,j) = sbcin
      grid%lcl(i,j) = ml%lcl_z
      grid%lfc(i,j) = ml%lfc_z
      grid%ml_lcl(i,j) = ml%lcl_z
      grid%ml_lcl_p(i,j) = ml%lcl_p
      grid%ml_lfc(i,j) = ml%lfc_z
      grid%ml_lfc_p(i,j) = ml%lfc_p
      grid%ml_el(i,j) = ml%el_z
      grid%ml_el_p(i,j) = ml%el_p
      grid%mu_lcl(i,j) = mu%lcl_z
      grid%mu_lcl_p(i,j) = mu%lcl_p
      grid%mu_lfc(i,j) = mu%lfc_z
      grid%mu_lfc_p(i,j) = mu%lfc_p
      grid%mu_el(i,j) = mu%el_z
      grid%mu_el_p(i,j) = mu%el_p
      grid%mu_source_p(i,j) = mu_source_p
   END SUBROUTINE sample_column

   REAL FUNCTION low_level_convergence(i,j,lower,upper,terrain) RESULT(conv)
      INTEGER, INTENT(IN) :: i, j, lower, upper
      REAL, INTENT(IN) :: terrain
      REAL :: bottom, top, du, dv, integral
      INTEGER :: k

      conv = missing
      bottom = 0.
      integral = 0.
      DO k = lower,upper
         top = MIN(1000.,(grid%ph_2(i,k+1,j)+grid%phb(i,k+1,j))/g-terrain)
         IF (top <= bottom) RETURN
         du = grid%u_2(i+1,k,j)/grid%msfuy(i+1,j) - grid%u_2(i,k,j)/grid%msfuy(i,j)
         dv = grid%v_2(i,k,j+1)/grid%msfvx(i,j+1) - grid%v_2(i,k,j)/grid%msfvx(i,j)
         integral = integral + (top-bottom)*(du/grid%dx + dv/grid%dy)
         IF (top >= 1000.) THEN
            conv = -grid%msftx(i,j)*grid%msfty(i,j)*integral/1000.
            RETURN
         END IF
         bottom = top
      END DO
   END FUNCTION low_level_convergence

   REAL FUNCTION bulk_shear_6km(i, j, lower, upper, z) RESULT(shear)
      INTEGER, INTENT(IN) :: i, j, lower, upper
      REAL, INTENT(IN) :: z(0:upper-lower+1)
      REAL, PARAMETER :: height = 6000.0
      REAL :: target, fraction, u0, u1, v0, v1, du, dv
      INTEGER :: k, level

      shear = -1.0
      target = z(0)+height
      DO level = 1, upper-lower+1
         IF (z(level) < target) CYCLE
         IF (.NOT. (z(level) >= target .AND. z(level) > z(level-1))) RETURN
         k = lower+level-1
         u1 = 0.5*(grid%u_2(i,k,j)+grid%u_2(i+1,k,j))
         v1 = 0.5*(grid%v_2(i,k,j)+grid%v_2(i,k,j+1))
         IF (level == 1) THEN
            u0 = grid%u10(i,j)
            v0 = grid%v10(i,j)
         ELSE
            u0 = 0.5*(grid%u_2(i,k-1,j)+grid%u_2(i+1,k-1,j))
            v0 = 0.5*(grid%v_2(i,k-1,j)+grid%v_2(i,k-1,j+1))
         END IF
         fraction = (target-z(level-1))/(z(level)-z(level-1))
         du = u0+fraction*(u1-u0)-grid%u10(i,j)
         dv = v0+fraction*(v1-v0)-grid%v10(i,j)
         shear = SQRT(du*du+dv*dv)
         RETURN
      END DO
   END FUNCTION bulk_shear_6km
END SUBROUTINE sample_domain_convective
SUBROUTINE sample_domain_storm_outlook(grid, refresh_cache, checkpoint)
   USE module_domain, ONLY: domain, get_ijk_from_grid, domain_clock_get
   USE module_utility, ONLY: WRFU_TimeInterval, WRFU_TimeIntervalGet
   USE module_diag_convective, ONLY: regional_storm_outlook
   USE, INTRINSIC :: iso_fortran_env, ONLY: int64, real64
   IMPLICIT NONE
   TYPE(domain), INTENT(INOUT) :: grid
   LOGICAL, INTENT(IN) :: refresh_cache, checkpoint
   TYPE(WRFU_TimeInterval) :: elapsed
   INTEGER :: ids, ide, jds, jde, kds, kde, ims, ime, jms, jme, kms, kme, ips, ipe, jps, jpe, kps, kpe
   INTEGER :: seconds, unsupported
   INTEGER(int64) :: start_count, end_count, rate
   INTEGER, ALLOCATABLE :: risk(:,:), cache(:,:), conditional(:,:), flag(:,:)
   REAL, ALLOCATABLE :: refl(:,:), score(:,:)
   LOGICAL, EXTERNAL :: wrf_dm_on_monitor
   LOGICAL :: monitor

   CALL SYSTEM_CLOCK(start_count,rate)
   CALL get_ijk_from_grid(grid, ids, ide, jds, jde, kds, kde, ims, ime, jms, jme, kms, kme, &
                         ips, ipe, jps, jpe, kps, kpe)
   CALL domain_clock_get(grid, timeSinceSimulationStart=elapsed)
   CALL WRFU_TimeIntervalGet(elapsed, S=seconds)
   monitor = wrf_dm_on_monitor()
   IF (monitor) THEN
      ! The WRF patch collectives expand unstaggered bounds by one at the
      ! upper domain edges. Keep this padding in the transport arrays.
      ALLOCATE(risk(ids:ide,jds:jde),cache(ids:ide,jds:jde),refl(ids:ide,jds:jde), &
               score(ids:ide,jds:jde),conditional(ids:ide,jds:jde),flag(ids:ide,jds:jde))
      flag = -1
      score = 0.0
   ELSE
      ALLOCATE(risk(1,1),cache(1,1),refl(1,1),score(1,1),conditional(1,1),flag(1,1))
   END IF

#ifdef DM_PARALLEL
   CALL wrf_patch_to_global_integer(grid%storm_risk_level, risk, grid%domdesc, ' ', 'xy', &
        ids, ide-1, jds, jde-1, 1, 1, ims, ime, jms, jme, 1, 1, ips, ipe, jps, jpe, 1, 1)
   CALL wrf_patch_to_global_integer(grid%storm_conditional, conditional, grid%domdesc, ' ', 'xy', &
        ids, ide-1, jds, jde-1, 1, 1, ims, ime, jms, jme, 1, 1, ips, ipe, jps, jpe, 1, 1)
   CALL wrf_patch_to_global_integer(grid%storm_clean_sample, cache, grid%domdesc, ' ', 'xy', &
        ids, ide-1, jds, jde-1, 1, 1, ims, ime, jms, jme, 1, 1, ips, ipe, jps, jpe, 1, 1)
   CALL wrf_patch_to_global_real(grid%refl_composite, refl, grid%domdesc, ' ', 'xy', &
        ids, ide-1, jds, jde-1, 1, 1, ims, ime, jms, jme, 1, 1, ips, ipe, jps, jpe, 1, 1)
#else
   conditional(ids:ide-1,jds:jde-1) = grid%storm_conditional(ids:ide-1,jds:jde-1)
   risk(ids:ide-1,jds:jde-1) = grid%storm_risk_level(ids:ide-1,jds:jde-1)
   cache(ids:ide-1,jds:jde-1) = grid%storm_clean_sample(ids:ide-1,jds:jde-1)
   refl(ids:ide-1,jds:jde-1) = grid%refl_composite(ids:ide-1,jds:jde-1)
#endif

   IF (monitor) CALL regional_storm_outlook(risk(ids:ide-1,jds:jde-1), refl(ids:ide-1,jds:jde-1), &
                                            cache(ids:ide-1,jds:jde-1), &
                                            score(ids:ide-1,jds:jde-1), grid%dx, grid%dy, &
                                            seconds, refresh_cache, unsupported, &
                                            conditional(ids:ide-1,jds:jde-1),flag(ids:ide-1,jds:jde-1))

#ifdef DM_PARALLEL
   CALL wrf_global_to_patch_integer(cache, grid%storm_clean_sample, grid%domdesc, ' ', 'xy', &
        ids, ide-1, jds, jde-1, 1, 1, ims, ime, jms, jme, 1, 1, ips, ipe, jps, jpe, 1, 1)
   CALL wrf_global_to_patch_integer(flag, grid%outlook_conditional, grid%domdesc, ' ', 'xy', &
        ids, ide-1, jds, jde-1, 1, 1, ims, ime, jms, jme, 1, 1, ips, ipe, jps, jpe, 1, 1)
   CALL wrf_global_to_patch_real(score, grid%storm_outlook_score, grid%domdesc, ' ', 'xy', &
        ids, ide-1, jds, jde-1, 1, 1, ims, ime, jms, jme, 1, 1, ips, ipe, jps, jpe, 1, 1)
#else
   grid%outlook_conditional(ids:ide-1,jds:jde-1) = flag(ids:ide-1,jds:jde-1)
   grid%storm_clean_sample(ids:ide-1,jds:jde-1) = cache(ids:ide-1,jds:jde-1)
   grid%storm_outlook_score(ids:ide-1,jds:jde-1) = score(ids:ide-1,jds:jde-1)
#endif
   IF (monitor .AND. rate > 0 .AND. .NOT. checkpoint) THEN
      CALL SYSTEM_CLOCK(end_count)
      WRITE(*,'(A,I0,1X,I0,1X,I0,1X,F12.7)') 'Storm outlook d',grid%id,seconds,unsupported, &
                                            REAL(end_count-start_count,real64)/REAL(rate,real64)
   END IF
END SUBROUTINE sample_domain_storm_outlook

SUBROUTINE apply_domain_storm_support(grid, use_convection, use_radar)
   USE module_domain, ONLY: domain, get_ijk_from_grid
   USE module_diag_convective, ONLY: storm_evidence, storm_support_limits, classify_storm
   IMPLICIT NONE
   TYPE(domain), INTENT(INOUT) :: grid
   LOGICAL, INTENT(IN) :: use_convection, use_radar
   REAL :: convergence, composite, cold_echo, rain
   INTEGER :: ids, ide, jds, jde, kds, kde, ims, ime, jms, jme, kms, kme, ips, ipe, jps, jpe, kps, kpe
   INTEGER :: i, j
   INTEGER, ALLOCATABLE :: local(:,:), evidence(:,:)
   REAL, ALLOCATABLE :: limit(:,:), patch(:,:)
   LOGICAL, EXTERNAL :: wrf_dm_on_monitor
   LOGICAL :: monitor

   CALL get_ijk_from_grid(grid, ids, ide, jds, jde, kds, kde, ims, ime, jms, jme, kms, kme, &
                         ips, ipe, jps, jpe, kps, kpe)
   ALLOCATE(local(ims:ime,jms:jme),patch(ims:ime,jms:jme))
   local = 1
   convergence = -9999.
   composite = -9999.
   cold_echo = -9999.
   rain = -9999.
   DO j = jps,MIN(jpe,jde-1)
      DO i = ips,MIN(ipe,ide-1)
         IF (use_convection) THEN
            convergence = grid%conv_1km(i,j)
            rain = grid%precip_1h(i,j)
         END IF
         IF (use_radar) THEN
            composite = grid%refl_composite(i,j)
            cold_echo = grid%refl_m10c(i,j)
         END IF
         local(i,j) = storm_evidence(convergence,composite,cold_echo,rain)
      END DO
   END DO

   monitor = wrf_dm_on_monitor()
   IF (monitor) THEN
      ALLOCATE(evidence(ids:ide,jds:jde),limit(ids:ide,jds:jde))
      limit = 1.
   ELSE
      ALLOCATE(evidence(1,1),limit(1,1))
   END IF
#ifdef DM_PARALLEL
   CALL wrf_patch_to_global_integer(local, evidence, grid%domdesc, ' ', 'xy', &
        ids, ide-1, jds, jde-1, 1, 1, ims, ime, jms, jme, 1, 1, ips, ipe, jps, jpe, 1, 1)
#else
   evidence(ids:ide-1,jds:jde-1) = local(ids:ide-1,jds:jde-1)
#endif
   IF (monitor) CALL storm_support_limits(evidence(ids:ide-1,jds:jde-1), grid%dx, grid%dy, &
                                         limit(ids:ide-1,jds:jde-1))
#ifdef DM_PARALLEL
   CALL wrf_global_to_patch_real(limit, patch, grid%domdesc, ' ', 'xy', &
        ids, ide-1, jds, jde-1, 1, 1, ims, ime, jms, jme, 1, 1, ips, ipe, jps, jpe, 1, 1)
#else
   patch(ids:ide-1,jds:jde-1) = limit(ids:ide-1,jds:jde-1)
#endif
   DO j = jps,MIN(jpe,jde-1)
      DO i = ips,MIN(ipe,ide-1)
         IF (grid%storm_risk_level(i,j) < 0) THEN
            grid%storm_initiation(i,j) = -1
            grid%storm_intensity(i,j) = -1
            grid%storm_conditional(i,j) = -1
            CYCLE
         END IF
         CALL classify_storm(grid%risk_cape(i,j),grid%risk_cape_mixed(i,j),grid%risk_cin(i,j), &
                             grid%effective_shear(i,j),grid%effective_srh(i,j),grid%xlat(i,j),patch(i,j), &
                             grid%storm_initiation(i,j),grid%storm_intensity(i,j), &
                             grid%storm_risk_level(i,j),grid%storm_conditional(i,j))
      END DO
   END DO
END SUBROUTINE apply_domain_storm_support
#endif
