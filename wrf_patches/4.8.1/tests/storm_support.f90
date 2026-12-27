program test_storm_support
   use module_diag_convective, only: storm_evidence, storm_support_limits
   use, intrinsic :: ieee_arithmetic, only: ieee_value, ieee_quiet_nan
   implicit none
   integer :: evidence(41,41)
   real :: limit(41,41), nan

   nan = ieee_value(0., ieee_quiet_nan)
   if (storm_evidence(nan,nan,nan,nan) /= 1) error stop 'missing inputs'
   if (storm_evidence(2.5e-4,nan,nan,nan) /= 2) error stop 'lift'
   if (storm_evidence(-0.001,29.,20.,20.) /= 1) error stop 'old rain'
   if (storm_evidence(0.,30.,nan,1.) /= 2) error stop 'rain and echo'
   if (storm_evidence(0.,30.,15.,nan) /= 2) error stop 'growing echo'
   if (storm_evidence(0.,45.,10.,nan) /= 1) error stop 'shallow echo'
   if (storm_evidence(0.,34.,30.,nan) /= 2) error stop 'weak composite'
   if (storm_evidence(0.,35.,30.,nan) /= 3) error stop 'deep echo'

   evidence = 1
   evidence(1,:) = 3
   call storm_support_limits(evidence,3000.,3000.,limit)
   if (any(limit /= 1.)) error stop 'boundary contamination'
   evidence(21,21) = 2
   call storm_support_limits(evidence,3000.,3000.,limit)
   if (limit(24,25) /= 1.5 .or. nint(limit(25,25)) /= 1) error stop '15 km circle'

   evidence(21,21) = 3
   call storm_support_limits(evidence,3000.,6000.,limit)
   if (limit(29,21) /= 2.5 .or. limit(21,25) /= 2.5) error stop '24 km circle'
   if (limit(33,21) /= 1.5 .or. nint(limit(34,21)) /= 1) error stop '36 km circle'
   if (limit(21,21) /= 3. .or. limit(21,13) /= 1.) error stop 'taper'
   evidence(2,2) = 3
   call storm_support_limits(evidence,9000.,9000.,limit)
   if (limit(1,2) /= 3. .or. limit(41,2) /= 1.) error stop 'clipped edges'
   print *, 'PASS storm support'
end program
