program test_storm_v2
   use module_diag_convective, only: storm_winds, classify_storm, regional_storm_outlook
   use, intrinsic :: ieee_arithmetic, only: ieee_is_nan, ieee_value, ieee_quiet_nan
   implicit none
   real :: z(0:6), u(0:6), v(0:6), cu, cv, shear, srh, score(9,9), refl(9,9)
   integer :: initiation, intensity, tier, conditional, count
   integer :: cache(9,9), risk(9,9), mask(9,9), flag(9,9)

   z = [0.,300.,1300.,2500.,4500.,5700.,7200.]
   u = z/300.
   v = 4.
   call storm_winds(z,u,v,-28.,0,3,10500.,cu,cv,shear,srh)
   if (abs(cu-10.) > 1.e-5 .or. abs(cv-11.5) > 1.e-5) error stop 'left mover'
   if (abs(shear-17.5) > 1.e-5 .or. abs(srh+62.5) > 1.e-4) error stop 'SH shear and SRH'
   call storm_winds(z,u,v,28.,2,4,11000.,cu,cv,shear,srh)
   if (abs(cv+3.5) > 1.e-5 .or. abs(srh-80.) > 1.e-4) error stop 'elevated northern mover'
   if (abs(shear-4850./300.) > 1.e-5) error stop 'elevated midpoint'
   call storm_winds(z,u,v,-27.,0,2,-9999.,cu,cv,shear,srh)
   if (shear /= -9999. .or. srh >= 0.) error stop 'open top'
   u = 8.
   call storm_winds(z,u,v,-27.,0,2,10000.,cu,cv,shear,srh)
   if (cu /= 8. .or. cv /= 4. .or. shear /= 0. .or. srh /= 0.) error stop 'uniform wind'
   call storm_winds(z,u,v,-27.,-1,-1,-9999.,cu,cv,shear,srh)
   if (shear /= -9999. .or. srh /= -9999.) error stop 'absent layer'

   call check(0.,0.,-9999.,0.,0.,1.,0,0,0,0)
   call check(400.,45.,-50.,8.,-50.,1.,1,1,1,0)
   call check(400.,45.,-50.,8.,-50.,2.,2,1,1,0)
   call check(400.,45.,-50.,8.,-50.,3.,3,1,2,0)
   call check(900.,90.,-60.,16.,-120.,1.,1,2,1,0)
   call check(900.,90.,-60.,16.,-120.,2.,2,2,2,0)
   call check(900.,90.,-10.,16.,-120.,3.,3,2,2,0)
   call check(1800.,200.,-120.,22.,-140.,1.,1,3,2,1)
   call check(1800.,200.,-10.,22.,-140.,1.,2,3,3,0)
   call check(1800.,200.,-50.,22.,-140.,3.,3,3,3,0)
   call check(1800.,200.,-10.,22.,140.,3.,3,2,2,0)
   call check(1800.,200.,-10.,22.,-9999.,3.,3,2,2,0)
   call check(1800.,200.,-250.,22.,-140.,3.,0,0,0,0)

   risk=2
   mask=1
   refl=0.
   cache=0
   call region(600,.true.)
   if (any(flag /= 1)) error stop 'conditional region'
   risk=3
   mask=0
   refl=45.
   call region(1200,.true.)
   if (any(flag /= 1)) error stop 'retained conditional region'
   call region(4201,.true.)
   if (any(flag /= 0) .or. any(score < 2.5)) error stop 'expired mask'
   risk=-1
   mask=-1
   call region(0,.false.)
   if (any(flag /= -1) .or. any(.not.ieee_is_nan(score))) error stop 'missing region'
   print *, 'PASS winds, storm matrix and conditional cache'
contains
   subroutine region(seconds,refresh)
      integer, intent(in) :: seconds
      logical, intent(in) :: refresh
      call regional_storm_outlook(risk,refl,cache,score,3000.,3000.,seconds,refresh,count,mask,flag)
   end subroutine
   subroutine check(c,m,h,b,r,e,i,j,t,f)
      real, intent(in) :: c,m,h,b,r,e
      integer, intent(in) :: i,j,t,f
      call classify_storm(c,m,h,b,r,-28.,e,initiation,intensity,tier,conditional)
      if (any([initiation,intensity,tier,conditional] /= [i,j,t,f])) error stop 'matrix mismatch'
   end subroutine
end program
