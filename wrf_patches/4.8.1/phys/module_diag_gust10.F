!WRF:MODEL_LAYER:PHYSICS

MODULE module_diag_gust10

   USE, INTRINSIC :: ieee_arithmetic, ONLY: ieee_is_finite
   USE module_model_constants, ONLY: g
   IMPLICIT NONE
   PRIVATE
   PUBLIC :: update_gust10, gust10_missing

   REAL, PARAMETER :: gust10_missing = -9999.0
   REAL, PARAMETER :: sigma_over_ust = 2.5, gust_sigma_factor = 2.0
   REAL, PARAMETER :: source_height = 1000.0
   REAL, PARAMETER :: rain_onset = 50.0, rain_full = 150.0          ! mm h-1
   REAL, PARAMETER :: downdraft_onset = 1.0, downdraft_full = 5.0   ! m s-1

CONTAINS

   SUBROUTINE update_gust10(u10, v10, ust, tke, use_myj_tke, precip, frozen_fraction, precip_dt, &
                           u, v, w, ph, phb, pending, &
                           wind_u_pending, wind_v_pending, gust_u_pending, gust_v_pending, &
                           ims, jms, kms, ips, ipe, jps, jpe, kps, kpe)

      INTEGER, INTENT(IN) :: ims, jms, kms, ips, ipe, jps, jpe, kps, kpe
      LOGICAL, INTENT(IN) :: use_myj_tke
      REAL, INTENT(IN) :: precip_dt
      REAL, INTENT(IN) :: u10(ims:,jms:), v10(ims:,jms:), ust(ims:,jms:), precip(ims:,jms:), frozen_fraction(ims:,jms:)
      REAL, INTENT(IN) :: tke(ims:,kms:,jms:), u(ims:,kms:,jms:), v(ims:,kms:,jms:), &
                          w(ims:,kms:,jms:), ph(ims:,kms:,jms:), phb(ims:,kms:,jms:)
      REAL, INTENT(INOUT) :: pending(ims:,jms:)
      REAL, INTENT(INOUT) :: wind_u_pending(ims:,jms:), wind_v_pending(ims:,jms:), &
                            gust_u_pending(ims:,jms:), gust_v_pending(ims:,jms:)

      INTEGER :: i, j, tke_level
      REAL :: sigma, rain_scale, rain_rate, speed_sq, speed, background
      REAL :: conv_speed, conv_u, conv_v, direction_u, direction_v, direction_speed

      ! MYJ carries TKE at interfaces. Use the first interface above the ground.
      tke_level = MIN(kps + 1, kpe)
      rain_scale = 0.0
      IF (precip_dt > 0.0) rain_scale = 3600.0 / precip_dt

      !$OMP PARALLEL DO PRIVATE(i,j,sigma,rain_rate,speed_sq,speed,background,conv_speed,conv_u,conv_v, &
      !$OMP                     direction_u,direction_v,direction_speed)
      DO j = jps, jpe
         DO i = ips, ipe
            IF (.NOT. ieee_is_finite(u10(i,j)) .OR. .NOT. ieee_is_finite(v10(i,j))) CYCLE
            IF (u10(i,j) == gust10_missing .OR. v10(i,j) == gust10_missing) CYCLE
            speed_sq = u10(i,j)**2 + v10(i,j)**2
            speed = SQRT(speed_sq)
            IF (wind_u_pending(i,j) == gust10_missing .OR. &
                speed_sq > wind_u_pending(i,j)**2 + wind_v_pending(i,j)**2) THEN
               wind_u_pending(i,j) = u10(i,j)
               wind_v_pending(i,j) = v10(i,j)
            END IF

            sigma = gust10_missing
            IF (ieee_is_finite(ust(i,j)) .AND. ust(i,j) >= 0.0) sigma = sigma_over_ust * ust(i,j)
            IF (use_myj_tke) THEN
               IF (ieee_is_finite(tke(i,tke_level,j)) .AND. tke(i,tke_level,j) >= 0.0) &
                  sigma = MAX(sigma, SQRT((2.0/3.0) * tke(i,tke_level,j)))
            END IF
            background = gust10_missing
            IF (sigma >= 0.0) background = speed + gust_sigma_factor * sigma

            ! Scan the low-level column only in heavy resolved precipitation.
            rain_rate = precip(i,j) * (1.0 - MAX(0.0, MIN(1.0, frozen_fraction(i,j)))) * rain_scale
            conv_speed = gust10_missing
            IF (rain_rate > rain_onset) THEN
               CALL convective_wind(i, j, kps, kpe, u10(i,j), v10(i,j), rain_rate, &
                                    u, v, w, ph, phb, ims, jms, kms, conv_speed, conv_u, conv_v)
               IF (conv_speed < speed) conv_speed = gust10_missing
            END IF

            IF (MAX(background, conv_speed) > pending(i,j)) THEN
               pending(i,j) = MAX(background, conv_speed)
               IF (conv_speed > background) THEN
                  gust_u_pending(i,j) = conv_u
                  gust_v_pending(i,j) = conv_v
               ELSE
                  direction_u = u10(i,j)
                  direction_v = v10(i,j)
                  direction_speed = speed
                  IF (direction_speed <= 0.0) THEN
                     ! At calm 10 m winds use the direction of the lowest model layer.
                     direction_u = 0.5 * (u(i,kps,j) + u(i+1,kps,j))
                     direction_v = 0.5 * (v(i,kps,j) + v(i,kps,j+1))
                     direction_speed = SQRT(direction_u**2 + direction_v**2)
                  END IF
                  gust_u_pending(i,j) = gust10_missing
                  gust_v_pending(i,j) = gust10_missing
                  IF (background == 0.0) THEN
                     gust_u_pending(i,j) = 0.0
                     gust_v_pending(i,j) = 0.0
                  ELSE IF (direction_speed > 0.0) THEN
                     gust_u_pending(i,j) = (direction_u / direction_speed) * background
                     gust_v_pending(i,j) = (direction_v / direction_speed) * background
                  END IF
               END IF
            END IF

         END DO
      END DO
      !$OMP END PARALLEL DO

   END SUBROUTINE update_gust10

   PURE SUBROUTINE convective_wind(i, j, kps, kpe, u10, v10, rain_rate, &
                                  u, v, w, ph, phb, ims, jms, kms, speed, wind_u, wind_v)

      INTEGER, INTENT(IN) :: i, j, kps, kpe, ims, jms, kms
      REAL, INTENT(IN) :: u10, v10, rain_rate
      REAL, INTENT(IN) :: u(ims:,kms:,jms:), v(ims:,kms:,jms:), w(ims:,kms:,jms:), &
                          ph(ims:,kms:,jms:), phb(ims:,kms:,jms:)
      REAL, INTENT(OUT) :: speed, wind_u, wind_v

      INTEGER :: k
      REAL :: ground_phi, lower_phi, upper_phi, height, lower_height
      REAL :: u_mass, v_mass, w_mass, lower_u, lower_v, lower_w, downdraft
      REAL :: fraction, weight, u_source, v_source

      speed = gust10_missing
      wind_u = 0.0
      wind_v = 0.0
      ground_phi = ph(i,kps,j) + phb(i,kps,j)
      lower_phi = ground_phi
      lower_height = 10.0
      lower_u = u10
      lower_v = v10
      lower_w = 0.0
      downdraft = 0.0

      DO k = kps, kpe - 1
         upper_phi = ph(i,k+1,j) + phb(i,k+1,j)
         height = (0.5 * (lower_phi + upper_phi) - ground_phi) / g
         lower_phi = upper_phi
         w_mass = 0.5 * (w(i,k,j) + w(i,k+1,j))
         IF (height <= source_height) downdraft = MAX(downdraft, -w_mass)
         IF (height <= lower_height) CYCLE
         u_mass = 0.5 * (u(i,k,j) + u(i+1,k,j))
         v_mass = 0.5 * (v(i,k,j) + v(i,k,j+1))

         IF (height >= source_height) THEN
            fraction = (source_height - lower_height) / (height - lower_height)
            downdraft = MAX(downdraft, -(lower_w + fraction * (w_mass - lower_w)))
            IF (downdraft > downdraft_onset) THEN
               ! Rain weighting follows AFWA. The resolved descent gate is additional.
               weight = MIN(1.0, (rain_rate - rain_onset) / (rain_full - rain_onset)) * &
                        MIN(1.0, (downdraft - downdraft_onset) / (downdraft_full - downdraft_onset))
               u_source = lower_u + fraction * (u_mass - lower_u)
               v_source = lower_v + fraction * (v_mass - lower_v)
               wind_u = u10 + weight * (u_source - u10)
               wind_v = v10 + weight * (v_source - v10)
               speed = SQRT(wind_u**2 + wind_v**2)
            END IF
            RETURN
         END IF

         lower_height = height
         lower_u = u_mass
         lower_v = v_mass
         lower_w = w_mass
      END DO

   END SUBROUTINE convective_wind

END MODULE module_diag_gust10

#if (EM_CORE == 1) && (DA_CORE != 1) && (WRFPLUS != 1)
SUBROUTINE sample_domain_gust10(grid)
   USE module_configure, ONLY: model_config_rec
   USE module_diag_gust10, ONLY: update_gust10
   USE module_domain, ONLY: domain, get_ijk_from_grid
   USE module_state_description, ONLY: MYJPBLSCHEME, DFI_NODFI, DFI_FST
   IMPLICIT NONE
   TYPE(domain), INTENT(INOUT) :: grid
   INTEGER :: ids, ide, jds, jde, kds, kde, ims, ime, jms, jme, kms, kme, ips, ipe, jps, jpe, kps, kpe
   LOGICAL :: use_myj_tke

   IF (model_config_rec%gusts(grid%id) /= 1) RETURN
   IF (grid%dfi_opt /= DFI_NODFI .AND. grid%dfi_stage /= DFI_FST) RETURN
   CALL get_ijk_from_grid(grid, ids, ide, jds, jde, kds, kde, ims, ime, jms, jme, kms, kme, &
                         ips, ipe, jps, jpe, kps, kpe)
   use_myj_tke = model_config_rec%bl_pbl_physics(grid%id) == MYJPBLSCHEME
   CALL update_gust10(grid%u10, grid%v10, grid%ust, grid%tke_pbl, use_myj_tke, &
                      grid%rainncv, grid%sr, grid%gust10_precip_dt, grid%u_2, grid%v_2, grid%w_2, grid%ph_2, grid%phb, &
                      grid%gust10_pending, grid%u10_at_max_pending, grid%v10_at_max_pending, &
                      grid%gustu10_pending, grid%gustv10_pending, &
                      ims, jms, kms, ips, MIN(ipe,ide-1), jps, MIN(jpe,jde-1), kps, MIN(kpe,kde))
END SUBROUTINE sample_domain_gust10

SUBROUTINE finalize_domain_gust10_step(grid)
   USE module_configure, ONLY: model_config_rec
   USE module_domain, ONLY: domain
   USE module_state_description, ONLY: DFI_NODFI, DFI_FST
   USE module_streams, ONLY: HISTORY_ALARM, first_auxhist, last_auxhist
   USE module_utility, ONLY: WRFU_AlarmIsRinging
   USE module_wrf_error
   IMPLICIT NONE
   TYPE(domain), INTENT(INOUT) :: grid
   INTEGER :: stream, alarm, rc

   IF (.NOT. grid%active_this_task) RETURN
   IF (model_config_rec%gusts(grid%id) /= 1) RETURN
   IF (grid%dfi_opt /= DFI_NODFI .AND. grid%dfi_stage /= DFI_FST) RETURN
   grid%gust10_precip_dt = grid%dt
   stream = model_config_rec%gust10_stream(grid%id)
   IF (stream < 0 .OR. stream > last_auxhist - first_auxhist + 1) THEN
      CALL wrf_error_fatal('gust10_stream must be 0 or a supported auxiliary history stream number')
   END IF
   alarm = HISTORY_ALARM
   IF (stream /= 0) alarm = first_auxhist + stream - 1
   IF (WRFU_AlarmIsRinging(grid%alarms(alarm), rc=rc)) CALL reset_domain_gust10(grid, .TRUE.)
END SUBROUTINE finalize_domain_gust10_step

SUBROUTINE reset_domain_gust10(grid, save_window)
   USE module_diag_gust10, ONLY: gust10_missing
   USE module_domain, ONLY: domain
   IMPLICIT NONE
   TYPE(domain), INTENT(INOUT) :: grid
   LOGICAL, INTENT(IN) :: save_window

   IF (save_window) THEN
      grid%gust10_max = grid%gust10_pending
      grid%u10_at_max = grid%u10_at_max_pending
      grid%v10_at_max = grid%v10_at_max_pending
      grid%gustu10 = grid%gustu10_pending
      grid%gustv10 = grid%gustv10_pending
   ELSE
      grid%gust10_max = gust10_missing
      grid%u10_at_max = gust10_missing
      grid%v10_at_max = gust10_missing
      grid%gustu10 = gust10_missing
      grid%gustv10 = gust10_missing
      grid%gust10_precip_dt = 0.0
   END IF
   grid%gust10_pending = gust10_missing
   grid%u10_at_max_pending = gust10_missing
   grid%v10_at_max_pending = gust10_missing
   grid%gustu10_pending = gust10_missing
   grid%gustv10_pending = gust10_missing
END SUBROUTINE reset_domain_gust10
#endif
